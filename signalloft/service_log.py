"""One bounded service log. Only closed, owned segments can be purged."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import stat
import time
from pathlib import Path

from . import config, util

MIB = 1024 * 1024
SEGMENT = 5 * MIB
DEFAULT = {"limit": 50, "days": 14, "level": "info"}


class Conflict(Exception):
    pass


def validate(policy):
    if (not isinstance(policy, dict) or policy.keys() != DEFAULT.keys()
            or type(policy["limit"]) is not int or policy["limit"] not in (10, 50, 100, 200)
            or type(policy["days"]) is not int or policy["days"] not in (3, 7, 14, 30)
            or policy["level"] not in ("info", "warning")):
        raise ValueError
    return policy


def owned_file(meta):
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_nlink != 1:
        raise OSError("日志文件不可用")


def metadata(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    owned_file(info)
    return info


class SafeFormatter(logging.Formatter):
    def formatException(self, exc_info):
        # Third-party exceptions may contain URLs or full request data.
        return exc_info[0].__name__


class ServiceLog(logging.Handler):
    def __init__(self, cfg):
        super().__init__()
        paths = cfg["paths"]
        root = Path(paths["state_dir"])
        self.path = Path(paths.get("log") or root / "service.log").expanduser()
        self.archive = self.path.with_name(self.path.name + ".archive")
        self.policy_path = root / "log-policy.json"
        self.legacy = self.path.with_name(self.path.name + ".legacy")
        self.launch = self.path.with_suffix(".launchd.log") if self.path == config.DEFAULT_LOG else None
        self.revision = secrets.token_hex(16)
        self.error = False
        self.unreadable = False
        self.policy = DEFAULT.copy()
        try:
            if metadata(self.policy_path):
                self.policy = validate(json.loads(self.policy_path.read_text(encoding="utf-8")))
        except (OSError, ValueError, RecursionError):
            self.unreadable = True
        self.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        self.setLevel(self.policy["level"].upper())

    def _segments(self):
        try:
            info = self.archive.lstat()
        except FileNotFoundError:
            return []
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError
        files = []
        for path in self.archive.iterdir():
            if re.fullmatch(r"[0-9a-f]{32}\.log", path.name):
                info = metadata(path)
                if info:
                    files.append((info.st_mtime_ns, path, info.st_ino, info.st_size))
        return sorted(files)

    @staticmethod
    def _expired(files, active_size, policy):
        size = active_size + sum(f[3] for f in files)
        cutoff = time.time_ns() - policy["days"] * 86400 * 10**9
        for entry in files:
            if entry[0] >= cutoff and size <= policy["limit"] * MIB:
                break
            size -= entry[3]
            yield entry

    @staticmethod
    def _delete(files):
        for stamp, path, inode, size in files:
            meta = metadata(path)
            if not meta or (meta.st_mtime_ns, meta.st_ino, meta.st_size) != (stamp, inode, size):
                raise Conflict
            path.unlink()

    def _rotate(self, extra):
        meta = metadata(self.path)
        if not meta or not meta.st_size:
            return 0
        if meta.st_size > SEGMENT:
            # A pre-upgrade, unbounded file is never silently subjected to the new retention policy.
            if metadata(self.legacy):
                raise OSError
            self.path.chmod(0o600)
            self.path.rename(self.legacy)
        elif (meta.st_size + extra > SEGMENT or
              time.localtime(meta.st_mtime)[:3] != time.localtime()[:3]):
            self.archive.mkdir(mode=0o700, exist_ok=True)
            self._segments()  # Validate the directory before moving the active file into it.
            self.path.chmod(0o600)
            self.path.rename(self.archive / (secrets.token_hex(16) + ".log"))
        else:
            return meta.st_size
        return 0

    def _maintain(self, extra=0):
        if self.unreadable:
            raise OSError
        active = self._rotate(extra)
        self._delete(self._expired(self._segments(), active + extra, self.policy))

    def maintain(self):
        with self.lock:
            try:
                self._maintain()
            except (OSError, Conflict):
                self.error = True

    def emit(self, record):
        # Handler.handle already holds the same lock used by maintenance and policy changes.
        try:
            line = self.format(record).replace("\n", " ").replace("\r", " ")
            data = line.encode("utf-8", "replace")[:8192].decode("utf-8", "ignore").encode() + b"\n"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._maintain(len(data))
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            try:
                owned_file(os.fstat(fd))
                os.fchmod(fd, 0o600)
                self.error = os.write(fd, data) != len(data)
            finally:
                os.close(fd)
        except (OSError, Conflict, ValueError):
            self.error = True

    def status(self):
        with self.lock:
            meta = metadata(self.path)
            files = self._segments()
            legacy = metadata(self.legacy)
            launch = self.launch and metadata(self.launch)
            redirected = False
            if launch:
                try:
                    redirected = any(os.path.samestat(launch, os.fstat(fd)) for fd in (1, 2))
                except OSError:
                    pass
            return {"policy": self.policy.copy(), "revision": self.revision,
                    "active": meta.st_size if meta else 0, "count": len(files),
                    "archived": sum(f[3] for f in files), "legacy": legacy.st_size if legacy else 0,
                    "launch": launch.st_size if launch else 0, "redirected": redirected,
                    "error": self.error or self.unreadable}

    def change(self, body):
        if set(body) - {"revision", "action", "policy", "confirm"} or body.get("action") not in ("save", "clean"):
            raise ValueError
        policy = validate(body.get("policy"))
        with self.lock:
            clean = body["action"] == "clean"
            if self.unreadable:
                raise OSError
            if self.revision != body.get("revision") or (clean and policy != self.policy):
                raise Conflict
            files = self._segments()
            meta = metadata(self.path)
            active = meta.st_size if meta else 0
            selected = files if clean else list(self._expired(files, active, policy))
            # New segments, policy changes and replaced files invalidate the confirmation.
            signed = repr((self.revision, clean, sorted(policy.items()), files, selected)).encode()
            proof = hashlib.sha256(signed).hexdigest()
            if "confirm" in body:
                if not isinstance(body["confirm"], str) or not hmac.compare_digest(body["confirm"].encode(), proof.encode()):
                    raise Conflict
            elif selected:
                size = sum(f[3] for f in selected)
                return {"preview": {"count": len(selected), "bytes": size, "confirm": proof,
                                    "remaining": active + sum(f[3] for f in files) - size}}
            if not clean:
                util.atomic_write_json(self.policy_path, policy, 0o600)
                self.policy = policy.copy()
                self.setLevel(policy["level"].upper())
            self.revision = secrets.token_hex(16)
            try:
                self._delete(selected)
            except (OSError, Conflict):
                self.error = True
                raise
            return {"logs": self.status()}
