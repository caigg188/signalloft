"""Local, on-demand measurements. No persistent process or usage history."""
from __future__ import annotations

import contextlib
import os
import secrets
import stat
import sys
import subprocess
import threading
import time
from pathlib import Path

from .config import PROJECT_DIR

_children = {}
_children_lock = threading.Lock()
_service = secrets.token_hex(8)


@contextlib.contextmanager
def tracking(process, label):
    token = secrets.token_hex(8)
    with _children_lock:
        _children[token] = (process, label)
    try:
        yield
    finally:
        with _children_lock:
            _children.pop(token, None)


def _seconds(value):
    days, _, hours = value.rpartition("-")
    result = 0.0
    for unit in hours.split(":"):
        result = result * 60 + float(unit)
    return result + int(days or 0) * 86400


def sample():
    with _children_lock:
        children = dict(_children)
    target = {os.getpid(): (_service, "service")}
    for token, (proc, label) in children.items():
        target[proc.pid] = (token, label)
    rows = []
    # ps on macOS reports RSS in KiB and cumulative CPU time. Never request argv or the environment.
    cmd = ["/bin/ps", "-o", "pid=,ppid=,rss=,time=", "-p", ",".join(map(str, target))]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=2, env={"LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return {"at": time.monotonic(), "processes": [], "partial": True}
    for line in result.stdout.splitlines():
        try:
            pid, parent, rss, cpu = line.split()
            token, label = target[int(pid)]
            if label != "service":
                with _children_lock:
                    if (int(parent) != os.getpid() or token not in _children or
                            children[token][0].poll() is not None):
                        continue
            rows.append({"id": token, "kind": label, "rss": int(rss) * 1024, "seconds": _seconds(cpu)})
        except (ValueError, KeyError):
            continue
    return {"at": time.monotonic(), "processes": rows, "partial": len(rows) != len(target)}


def _measure(path, seen, *, required=False):
    """Count each regular file once. Ignore symlinks within managed directories."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        if required:
            raise
        return 0
    identity = (info.st_dev, info.st_ino)
    if identity in seen:
        return 0
    if stat.S_ISLNK(info.st_mode):
        if required:
            raise OSError
        return 0
    seen.add(identity)
    if stat.S_ISREG(info.st_mode):
        return info.st_size
    if stat.S_ISDIR(info.st_mode):
        return sum(_measure(item, seen) for item in path.iterdir())
    return 0


def _program(project):
    seen = set()
    size = sum(_measure(project / name, seen) for name in
               ("signalloft", "web", "data", "scripts", "base.yaml", "rules.yaml", "requirements.txt"))
    env = project / ".venv"
    if env.is_symlink():
        # Attribute only the active virtual environment, never an arbitrary symlink target.
        env = env.resolve(strict=True)
        if (sys.prefix == sys.base_prefix or env != Path(sys.prefix).resolve()
                or not (env / "pyvenv.cfg").is_file()):
            raise OSError
    return size + _measure(env, seen, required=True)


class Storage:
    def __init__(self, cfg, logs):
        self.cfg = cfg
        self.logs = logs
        self.lock = threading.Lock()
        self.sizes = {}
        self.checked = 0

    def snapshot(self, refresh=False):
        with self.lock:
            now = time.monotonic()
            if refresh or "program" not in self.sizes:
                try:
                    self.sizes["program"] = _program(PROJECT_DIR)
                except (OSError, RuntimeError):
                    self.sizes["program"] = None
            if refresh or not self.checked or now - self.checked >= 60:
                root = Path(self.cfg["paths"]["state_dir"])
                db = [root / ("history.db" + suffix) for suffix in ("", "-wal", "-shm", "-journal")]
                cache = [root / name for name in ("cache", "rulesets")]
                excluded = {*db, *cache, self.logs.path, self.logs.legacy, self.logs.archive, self.logs.launch}
                seen = set()
                for name, paths in (("history", db), ("cache", cache), ("other", [])):
                    try:
                        if name == "other":
                            paths = [p for p in root.iterdir() if p not in excluded]
                            if self.cfg.get("_config_path"):
                                paths.append(Path(self.cfg["_config_path"]))
                            if self.cfg["paths"].get("sources_dir"):
                                sources = Path(self.cfg["paths"]["sources_dir"])
                                if sources.parent != root and not sources.is_symlink() and sources.is_dir():
                                    paths.extend(f for f in sources.iterdir()
                                                 if f.suffix in (".yaml", ".yml") and f.is_file())
                        self.sizes[name] = sum(_measure(p, seen) for p in paths)
                    except OSError:
                        self.sizes[name] = None
                self.checked = now
            try:
                log = self.logs.status()
                self.sizes["logs"] = sum(log[k] for k in ("active", "archived", "legacy", "launch"))
            except OSError:
                self.sizes["logs"] = None
            return self.sizes.copy()
