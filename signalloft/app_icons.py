"""Local macOS artwork for application names already present in usage reports."""
from __future__ import annotations

import base64
import json
import plistlib
import re
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from collections import OrderedDict
from pathlib import Path
from xml.parsers.expat import ExpatError

from .local import extra_app_dirs
from .usage_meter import process_name

MAX_BYTES = 8 * 1024 * 1024  # Includes base64 overhead. Nothing is persisted.
REFRESH_SECONDS = 300
SCRIPT = Path(__file__).with_suffix(".jxa")
ROLE = re.compile(r"(?: helper)? \((?:aperitif(?: (?:alerts|renderer|gpu|plugin|utility))?"
                  r"|renderer|gpu|plugin|utility|alerts)\)$| helper$")
# Avoid binding a shared runtime or system service to a random bundled executable.
GENERIC = {"", "app", "helper", "electron", "java", "launcher", "node", "python", "python3",
           "bash", "zsh", "sh", "bun", "curl", "system", "unknown", "null", "helpd",
           "com.apple.webkit.networking"}
# Exact executables shipped inside these bundles. Resolve only through the
# existing index so an absent or ambiguous parent cannot supply an icon.
PARENTS = {
    "ego": "com.citrolabs.ego.lite",
    "egoupdater": "com.citrolabs.ego.lite",
    "magpie-bun": "com.yetone.magpie",
    "chatterflyservices": "com.tencent.inputmethod.chatterfly",
    "chatterflytaskmanager": "com.tencent.inputmethod.chatterfly",
    "doubaoimesettings": "com.bytedance.inputmethod.doubaoime",
    "uuremoteserver": "com.netease.uuremote",
    "uuremoteservice": "com.netease.uuremote",
    "uuremoteupdater": "com.netease.uuremote",
    "uuremotedaemon": "com.netease.uuremote",
    "wpscloudsvr": "com.kingsoft.wpsoffice.mac",
    "promecefpluginhost": "com.kingsoft.wpsoffice.mac",
    "wecom-agent": "com.tencent.weworkmac",
    "wecomagentassistant": "com.tencent.weworkmac",
}


def _key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).casefold().split())


def _match(index, name):
    if not process_name(name):
        return None
    key = _key(name)
    if key in index:  # An actual bundle ID may itself end in ".app".
        return index[key]
    key = ROLE.sub("", key.removesuffix(".app"))
    return index.get(PARENTS.get(key, key))


def _roots(volume=None):
    return (Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications",
            Path("/Library/Input Methods"), Path.home() / "Library/Input Methods",
            *extra_app_dirs(volume))


def _bundles(roots):
    # Search the installation directories and one level of folders (Utilities,
    # vendor suites). Do not descend into apps or follow links outside these roots.
    for root in roots:
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            if child.suffix == ".app":
                yield child
            elif not child.name.startswith(".") and not child.is_symlink() and child.is_dir():
                yield from child.glob("*.app")


def _index(roots):
    matches = {}
    for candidate in _bundles(roots):
        try:
            path = candidate.resolve(strict=True)
            if path.suffix != ".app" or not any(path.is_relative_to(root) for root in roots):
                continue
            plist = (path / "Contents/Info.plist").resolve(strict=True)
            if not plist.is_relative_to(path):
                continue
            info = plist.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 2 * 1024 * 1024:
                continue
            data = plistlib.loads(plist.read_bytes())
        except (OSError, ValueError, RuntimeError, ExpatError, plistlib.InvalidFileException):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("CFBundleIdentifier"), str):
            continue
        labels = (path.stem, candidate.stem, data.get("CFBundleIdentifier"), data.get("CFBundleName"),
                  data.get("CFBundleDisplayName"), data.get("CFBundleExecutable"))
        for label in labels:
            if not isinstance(label, str) or (key := _key(label)) in GENERIC:
                continue
            # Two different bundles claiming the same name are not a safe match.
            if matches.setdefault(key, path) != path:
                matches[key] = None
    return matches


def _render(paths):
    result = subprocess.run(
        ["/usr/bin/osascript", "-l", "JavaScript", str(SCRIPT)],
        input=json.dumps([str(p) for p in paths]).encode(), stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=True, timeout=4,
    )
    images = json.loads(result.stdout)
    if not isinstance(images, list) or len(images) != len(paths):
        return {}
    valid = {}
    for path, image in zip(paths, images):
        if not isinstance(image, str) or len(image) > 65536:
            continue
        try:
            png = base64.b64decode(image, validate=True)
        except ValueError:
            continue
        if (png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00@\x00\x00\x00@")
                and png.endswith(b"IEND\xaeB\x60\x82")):
            valid[path] = image
    return valid


class AppIcons:
    """One bounded cache per service. No acquisition or SQLite lock during AppKit calls."""

    def __init__(self, volume=None):
        self.volume = volume
        self.lock = threading.Lock()
        self.index = {}
        self.expires = self.retry = 0
        self.images = OrderedDict()
        self.size = 0

    def lookup(self, names):
        if sys.platform != "darwin" or not names:
            return {}
        with self.lock:
            now = time.monotonic()
            if now >= self.expires:
                self.index = _index(_roots(self.volume))
                self.expires = now + REFRESH_SECONDS
                self.images.clear()
                self.size = 0
            paths = {n: p for n in names if (p := _match(self.index, n))}
            missing = list(dict.fromkeys(p for p in paths.values() if p not in self.images))
            if missing and now >= self.retry:
                try:
                    rendered = _render(missing)
                except (subprocess.SubprocessError, OSError, ValueError):
                    self.retry = time.monotonic() + 30
                    rendered = {}
                for path, image in rendered.items():
                    self.images[path] = image
                    self.size += len(image)
            for path in paths.values():
                if path in self.images:
                    self.images.move_to_end(path)
            while self.size > MAX_BYTES:
                self.size -= len(self.images.popitem(last=False)[1])
            return {n: self.images[p] for n, p in paths.items() if p in self.images}
