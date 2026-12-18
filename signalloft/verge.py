"""macOS integration. Verify executables, installation targets and release hosts locally."""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import platform
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import unquote_plus, urlencode, urlsplit

import yaml

from . import build, clash_api, local, util
from .config import current_profile_path, load_yaml
from .formats import FormatError

BUNDLE = "io.github.clash-verge-rev.clash-verge-rev"
APP = "Clash Verge.app"
CORE = "Contents/MacOS/verge-mihomo"
REPO = "clash-verge-rev/clash-verge-rev"
OFFICIAL = "https://github.com/" + REPO + "/releases/download/"
REQUIREMENT = f'anchor apple generic and identifier "{BUNDLE}" and certificate leaf[subject.OU] = "JPH3Z7PPBB"'
MAX_DMG = 350 * 1024 * 1024


def run(*args, data=None, timeout=30):
    return subprocess.run(args, input=data, capture_output=True, check=True, timeout=timeout).stdout


def verified(app, version=None):
    if not (app / CORE).is_file() or not os.access(app / CORE, os.X_OK):
        raise FormatError("客户端缺少 Mihomo 内核")
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    found = info["CFBundleShortVersionString"]
    if info["CFBundleIdentifier"] != BUNDLE or (version and version != found):
        raise FormatError("客户端身份或版本不匹配")
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", "-R=" + REQUIREMENT, str(app))
    if version:
        minimum = info.get("LSMinimumSystemVersion")
        if minimum:

            def parts(number):
                return tuple(int(v) for v in (number + ".0.0").split(".")[:3])

            if parts(platform.mac_ver()[0]) < parts(minimum):
                raise FormatError("此版本需要更高版本的 macOS")
        run("/usr/sbin/spctl", "--assess", "--type", "execute", str(app))
    return found


def discover(cfg):
    if sys.platform != "darwin":
        return None
    binary = Path(cfg["clash"]["binary"]).resolve()
    candidates = [binary.parent.parent.parent] if str(binary).endswith("/" + CORE) else []
    try:
        script = f'ObjC.import("AppKit"); ObjC.unwrap($.NSWorkspace.sharedWorkspace.URLForApplicationWithBundleIdentifier("{BUNDLE}").path)'
        found = run("/usr/bin/osascript", "-l", "JavaScript", "-e", script, timeout=5).decode().strip()
        if found.startswith("/"):
            candidates.append(Path(found))
    except (OSError, subprocess.SubprocessError):
        pass
    extra = local.extra_app_dirs(cfg.get("local", {}).get("external_volume"))
    candidates.extend(d / APP for d in (Path("/Applications"), Path.home() / "Applications", *extra))
    for app in dict.fromkeys(candidates):
        if (
            not app.is_dir()
            or "AppTranslocation" in str(app.resolve())
            or str(app.resolve()).startswith("/Volumes/Clash Verge")
        ):
            continue
        try:
            version = verified(app)
            if not binary.is_file() or str(binary).endswith("/" + CORE):
                cfg["clash"]["binary"] = str(app / CORE)
            return app.resolve(), version
        except (FormatError, OSError, subprocess.SubprocessError, KeyError, plistlib.InvalidFileException):
            continue
    return None


def install_dir(volume=None):
    if sys.platform != "darwin":
        raise FormatError("自动安装仅支持 macOS")
    if volume:
        try:
            directory = local.checked_volume(volume, 1024**3) / "Applications"
        except OSError:
            raise FormatError("指定外置卷不可用，请检查挂载、权限和空间") from None
    else:
        directory = Path.home() / "Applications"
    directory.mkdir(exist_ok=True)
    if directory.is_symlink() or not os.access(directory, os.W_OK) or shutil.disk_usage(directory).free < 1024**3:
        raise FormatError("应用目录不可写或可用空间不足 1 GiB")
    return directory


class OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlsplit(newurl)
        if (
            p.scheme != "https"
            or p.hostname
            not in ("github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com")
            or p.username is not None
            or p.port not in (None, 443)
        ):
            raise FormatError("已阻止非官方重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def official(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), OfficialRedirect())
    return opener.open(urllib.request.Request(url, headers={"User-Agent": "signalloft"}), timeout=25)


def asset(release, arch):
    tag = release["tag_name"]
    if release.get("draft") or release.get("prerelease") or not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise FormatError("官方稳定版信息不完整")
    name = f"Clash.Verge_{tag[1:]}_{arch}.dmg"
    url = OFFICIAL + tag + "/" + name
    for item in release["assets"]:
        if (
            item["name"] == name
            and item["browser_download_url"] == url
            and re.fullmatch(r"sha256:[a-f0-9]{64}", item.get("digest") or "")
            and 0 < item["size"] <= MAX_DMG
        ):
            return {
                "version": tag[1:],
                "url": url,
                "digest": item["digest"][7:],
                "size": item["size"],
                "arch": arch,
            }
    raise FormatError("没有适用于本机且带有官方摘要的安装包")


def latest():
    arch = platform.machine()
    if arch == "x86_64":
        try:
            if run("/usr/sbin/sysctl", "-n", "hw.optional.arm64").strip() == b"1":
                arch = "arm64"
        except subprocess.SubprocessError:
            pass
    if sys.platform != "darwin" or arch not in ("arm64", "x86_64"):
        raise FormatError("本机暂不支持自动安装")
    with official("https://api.github.com/repos/" + REPO + "/releases/latest") as resp:
        return asset(json.loads(resp.read(2097152)), "aarch64" if arch == "arm64" else "x64")


def stage_install(item, directory, progress):
    target = directory / APP
    if target.exists() or target.is_symlink():
        raise FormatError("同名应用已存在，请检查后重新检测")
    with tempfile.TemporaryDirectory(prefix=".signalloft-install-", dir=directory) as temp:
        root = Path(temp)
        image, mount, staged = root / "verge.dmg", root / "mount", root / APP
        digest = hashlib.sha256()
        deadline = time.monotonic() + 600
        with official(item["url"]) as resp, image.open("xb") as stream:
            while chunk := resp.read(256 * 1024):
                if stream.tell() + len(chunk) > item["size"] or time.monotonic() > deadline:
                    raise FormatError("安装包过大或下载超时")
                digest.update(chunk)
                stream.write(chunk)
                progress("下载中", int(stream.tell() * 100 / item["size"]))
        if image.stat().st_size != item["size"] or digest.hexdigest() != item["digest"]:
            raise FormatError("安装包 SHA-256 或大小不符")
        progress("正在验证签名", 100)
        run(
            "/usr/bin/hdiutil",
            "attach",
            "-readonly",
            "-nobrowse",
            "-noautoopen",
            "-mountpoint",
            str(mount),
            str(image),
            timeout=90,
        )
        try:
            source = mount / APP
            if source.is_symlink():
                raise FormatError("安装包结构异常")
            verified(source, item["version"])
            arch = {"aarch64": "arm64", "x64": "x86_64"}[item["arch"]]
            for binary in ("Contents/MacOS/clash-verge", CORE):
                run("/usr/bin/lipo", "-verify_arch", arch, str(source / binary))
            run("/usr/bin/ditto", str(source), str(staged), timeout=120)
            verified(staged, item["version"])
        finally:
            run("/usr/bin/hdiutil", "detach", str(mount), timeout=60)
        progress("正在安装", 100)
        # Darwin renamex_np(RENAME_EXCL) refuses to replace an existing application.
        if ctypes.CDLL(None).renamex_np(os.fsencode(staged), os.fsencode(target), 4) != 0:
            raise FormatError("无法安装，请检查同名应用与目录权限")
    return target


def open_config(app, name, url):
    # Pass sensitive data through stdin. Target the verified app, never the default scheme handler.
    script = """
    ObjC.import("AppKit")
    const bytes = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile
    const input = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(bytes, 4)))
    const result = $.NSWorkspace.sharedWorkspace.openURLsWithApplicationAtURLOptionsConfigurationError(
        $([$.NSURL.URLWithString(input.url)]), $.NSURL.fileURLWithPath(input.app), 0, $({}), null)
    if (!result || !result.processIdentifier) throw Error("Launch failed")
    """
    link = "clash-verge://install-config?" + urlencode({"name": name, "url": url})
    run(
        "/usr/bin/osascript",
        "-l",
        "JavaScript",
        "-e",
        script,
        data=json.dumps({"url": link, "app": str(app)}).encode(),
    )


_MARKER = re.compile(r"SignalLoft-[a-f0-9]{32}")


def runtime_marker(names):
    return next((name for name in names if isinstance(name, str) and _MARKER.fullmatch(name)), None)


def mark_profile(cfg, profile, previous_hash):
    """Add a version witness only once a proxy name is reused for different settings.

    Mihomo exposes random instance IDs, group members and types, but no endpoint
    or credential fingerprint. Keep old installations byte-stable until needed.
    """
    if not previous_hash:
        return
    raw = build._published_text(current_profile_path(cfg), previous_hash)
    if raw:
        try:
            old = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
            names = {p["name"]: p for p in old["proxies"]}
            if not runtime_marker(g["name"] for g in old.get("proxy-groups", ())):
                if all(p["name"] not in names or names[p["name"]] == p for p in profile["proxies"]):
                    return
        except (TypeError, ValueError, KeyError, yaml.YAMLError, RecursionError):
            pass  # A missing/unreadable publication cannot rule out reuse.
    key = cfg["server"]["sub_token"].encode()
    data = json.dumps(profile, ensure_ascii=False, default=str, separators=(",", ":")).encode()
    digest = hmac.digest(key, b"runtime\0" + data, "sha256").hex()[:32]
    profile["proxy-groups"].append(
        {"name": "SignalLoft-" + digest, "type": "select", "hidden": True, "proxies": ["REJECT"]}
    )


def _kind(value):
    value = str(value or "").lower().replace("-", "")
    return {"shadowsocks": "ss", "shadowsocksr": "ssr", "selector": "select",
            "hy2": "hysteria2"}.get(value, value)


def matches_node(name, protocol, info):
    return bool(isinstance(info, dict) and info and "all" not in info and "now" not in info
                and info.get("name", name) == name
                and (not protocol or _kind(info.get("type")) == _kind(protocol)))


def marker_matches(marker, info):
    return (isinstance(info, dict) and info.get("name", marker) == marker
            and info.get("all") == ["REJECT"] and info.get("now", "REJECT") == "REJECT"
            and _kind(info.get("type", "select")) == "select")


def runtime_nodes(profile, runtime):
    """Individual nodes remain usable while unrelated groups are pending."""
    if not isinstance(runtime, dict):
        return {}
    marker = runtime_marker(g["name"] for g in profile.get("proxy-groups") or [])
    if marker and not marker_matches(marker, runtime.get(marker)):
        return {}
    return {p["name"]: runtime[p["name"]] for p in profile.get("proxies") or []
            if p.get("type") and matches_node(p["name"], p["type"], runtime.get(p["name"]))}


def runtime_evidence(profile, runtime):
    """Distinguish a compatible structure from a matching version witness."""
    if not profile.get("proxies") or len(runtime_nodes(profile, runtime)) != len(profile["proxies"]):
        return ""
    groups = profile.get("proxy-groups") or []
    for group in groups:
        info = runtime.get(group["name"])
        if (not isinstance(info, dict) or info.get("name", group["name"]) != group["name"]
                or not group.get("proxies") or info.get("all") != group["proxies"]
                or (info.get("now") and info["now"] not in info["all"])
                or (group.get("type") and info.get("type") and _kind(group["type"]) != _kind(info["type"]))):
            return ""
    return "active" if runtime_marker(g["name"] for g in groups) else "matched"


class Setup:
    def __init__(self, config, store):
        self.cfg = config
        self.store = store
        self.lock = threading.Lock()
        self.offer = self.app = None
        self.job = {}
        self.cancelled = threading.Event()

    def _url(self):
        server = self.cfg["server"]
        return f"http://127.0.0.1:{server['port']}/sub/{server['sub_token']}/clash.yaml"

    def _progress(self, phase, percent):
        if self.cancelled.is_set():
            raise FormatError("已取消安装")
        self.job = {"running": True, "phase": phase, "percent": percent}

    def _install(self, item, directory):
        try:
            path = stage_install(item, directory, self._progress)
            self.cfg["clash"]["binary"] = str(path / CORE)
            self.app = (path, item["version"])
            self.job = {"phase": "安装完成"}
        except FormatError as exc:
            self.job = {"error": str(exc)}
        except Exception:
            self.job = {"error": "下载安装或签名验证失败，请从官网手动安装后重新检测"}

    def _matches(self, item, name):
        if item.get("type") != "remote" or not isinstance(item.get("url"), str):
            return False
        url, separator, query = item["url"].partition("?")
        if url != self._url():
            return False
        # Older local profiles append the display name to the exact subscription endpoint.
        return not separator or (
            query.startswith("name=") and not any(c in query for c in "&#?") and unquote_plus(query[5:]) == name
        )

    def _status(self):
        state = self.store.state
        path = current_profile_path(self.cfg)
        ready = bool(state.get("profile_hash") and path.is_file())
        name = self.cfg["paths"].get("profile_name", "本机聚合")
        result = {
            "ok": True,
            "installed": self.app[1] if self.app else "",
            "job": self.job,
            "name": name,
            "directory": str(self.app[0].parent) if self.app else "",
            "ready": ready,
            "stage": "ready" if ready else "empty",
            "nodes": state.get("profile", {}).get("nodes", 0),
            "fetched": ready and (state.get("clash") or {}).get("last_served_hash") == state["profile_hash"],
        }
        if not ready:
            return result
        root = Path(self.cfg["clash"]["data_dir"])
        if state.get("verge_handoff") in ("send_failed", "unconfirmed"):
            result["stage"] = state["verge_handoff"]
        elif state.get("verge_sent"):
            result["stage"] = "sent"
        try:
            registry = root / "profiles.yaml"
            if not registry.exists():
                return result
            doc = load_yaml(registry)
            if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
                return dict(result, stage="unknown")
            entries = [p for p in doc["items"] if isinstance(p, dict)]
            matches = [p for p in entries if self._matches(p, name)]
            if not matches:
                if any(p.get("name") == name for p in entries):
                    result["stage"] = "conflict"
                return result
            selected = next((p for p in matches if p.get("uid") and p["uid"] == doc.get("current")), None)
            if not selected:
                return dict(result, stage="saved")
            result["stage"] = "current"
            file = selected.get("file", "")
            if not file or Path(file).name != file:
                return result
            saved = root / "profiles" / file
            if not saved.is_file() or saved.is_symlink():
                return result
            raw = build._published_text(saved, state["profile_hash"])
            if raw is None:
                return dict(result, stage="outdated")
            runtime = (clash_api.request(self.cfg, "/proxies", timeout=2) or {}).get("proxies") or {}
            if runtime:
                profile = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
                evidence = runtime_evidence(profile, runtime)
                if (evidence and load_yaml(registry) == doc
                        and build._published_text(path, state["profile_hash"]) is not None
                        and build._published_text(saved, state["profile_hash"]) is not None):
                    result["stage"] = evidence
            return result
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
            return dict(result, stage="unknown")

    def action(self, action, body):
        with self.lock:
            if action == "install" and set(body) == {"offer"}:
                if not self.offer or self.offer["key"] != body["offer"] or time.monotonic() >= self.offer["until"]:
                    raise FormatError("安装确认已过期，请重新检查版本")
                directory = install_dir(self.cfg.get("local", {}).get("external_volume"))
                if directory != self.offer["directory"]:
                    raise FormatError("安装目录已变化，请重新检查版本")
                if discover(self.cfg):
                    raise FormatError("已发现 Clash Verge，请重新检测")
                self.cancelled.clear()
                self._progress("准备下载", 0)
                item, self.offer = self.offer["item"], None
                threading.Thread(target=self._install, args=(item, directory), daemon=True).start()
            elif body and not (action == "connect" and set(body) == {"retry"} and body["retry"] is True):
                raise ValueError
            elif action == "cancel":
                self.cancelled.set()
            elif action == "copy":
                if not self._status()["ready"]:
                    raise FormatError("请先生成聚合订阅")
                return {"ok": True, "url": self._url()}
            elif action == "status":
                pass
            elif self.job.get("running"):
                raise FormatError("正在安装，请稍后再试")
            elif action == "detect":
                self.app = discover(self.cfg)
                self.job = {}
            elif action == "release":
                directory = install_dir(self.cfg.get("local", {}).get("external_volume"))
                if self.app:
                    raise FormatError("已检测到客户端")
                item = latest()
                self.offer = {
                    "directory": directory,
                    "key": secrets.token_urlsafe(),
                    "until": time.monotonic() + 600,
                    "item": item,
                }
                return {
                    "ok": True,
                    "offer": self.offer["key"],
                    "version": item["version"],
                    "arch": item["arch"],
                    "size": item["size"],
                    "directory": str(directory),
                }
            elif action == "connect":
                self.app = discover(self.cfg)
                status = self._status()
                allowed = ("send_failed", "unconfirmed", "sent") if body else ("ready",)
                if status["stage"] not in allowed:
                    return status
                if not self.app:
                    raise FormatError("未发现通过验证的 Clash Verge Rev")
                # A timeout or restart can happen after macOS accepted the URL.
                # Persist uncertainty first and only retry at the user's request.
                self.store.update(lambda state: state.update(verge_handoff="unconfirmed", verge_sent=None))
                try:
                    open_config(self.app[0], status["name"], self._url())
                except OSError:
                    self.store.update(lambda state: state.update(verge_handoff="send_failed"))
                except subprocess.SubprocessError:
                    pass
                else:
                    self.store.update(lambda state: state.update(verge_handoff=None, verge_sent=util.iso()))
            else:
                raise ValueError
            return self._status()
