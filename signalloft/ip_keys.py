"""Private SQLite storage for personal IP integrations. Never return a key to the UI."""
from __future__ import annotations

import math
import os
import re
import secrets
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import ip_sources, util

FILES = {"radar": "radar.key", "abuse": "abuseipdb.key", "ipapi": "ipapi-is.key", "proxycheck": "proxycheck.key"}
FORMAT = re.compile(r"[A-Za-z0-9._~+=/-]{8,256}")
OUTCOMES = {"ok", "empty", "denied", "limited", "timeout", "offline", "tls", "failed", "invalid",
            "unconfirmed", "connected", "ambiguous"}
PRIMARY_ERRORS = {"tls", "offline", "timeout"}
DATABASE = "ip-keys.db"


def _private(meta):
    return (stat.S_ISREG(meta.st_mode) and meta.st_uid == os.getuid() and meta.st_nlink == 1
            and stat.S_IMODE(meta.st_mode) == 0o600)


def read(root: Path, name: str):
    """Single-source readers get the same database generation as the report service."""
    return Store(root).snapshot()[0][name]


def _legacy(path):
    """Read only an owner-private, ordinary single-link file. Identify it without hashing its contents."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            meta = os.fstat(fd)
            if _private(meta) and meta.st_size <= 512:
                value = file.read(513).decode("ascii").strip()
                if FORMAT.fullmatch(value):
                    revision = util.sha256_text(str((meta.st_dev, meta.st_ino, meta.st_ctime_ns, meta.st_mtime_ns)))
                    return revision, value
    except (OSError, UnicodeError):
        pass


class Store:
    def __init__(self, root: Path):
        self.root = root.absolute()
        self.path = self.root / DATABASE
        self.unsaved = set()

    @contextmanager
    def _connect(self, create=False):
        parent = self.root.lstat()
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o022:
            raise OSError("unsafe IP key directory")
        if create:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
        if not _private(self.path.lstat()):
            raise OSError("unsafe IP key database")
        for suffix in ("-journal", "-wal", "-shm"):
            try:
                meta = self.path.with_name(DATABASE + suffix).lstat()
            except FileNotFoundError:
                continue
            if not _private(meta):
                raise OSError("unsafe IP key journal")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            yield db

    def initialize(self):
        """Called only by the serving process after taking the writer lock and binding the port."""
        legacy = {}
        with self._connect(create=True) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS ip_keys (
                provider TEXT PRIMARY KEY, revision TEXT NOT NULL DEFAULT 'absent', secret TEXT,
                last TEXT, checked_at TEXT, auth TEXT, auth_at TEXT, retry_until REAL NOT NULL DEFAULT 0)""")
            columns = {r["name"] for r in db.execute("PRAGMA table_info(ip_keys)")}
            if "primary_error" not in columns:
                db.execute("ALTER TABLE ip_keys ADD COLUMN primary_error TEXT")
            if "elapsed_ms" not in columns:
                db.execute("ALTER TABLE ip_keys ADD COLUMN elapsed_ms INTEGER")
            if "reason" not in columns:
                db.execute("ALTER TABLE ip_keys ADD COLUMN reason TEXT")
                db.execute("ALTER TABLE ip_keys ADD COLUMN http_status INTEGER")
                # Earlier releases inferred key validity from anonymous-capable lookups.
                db.execute("""UPDATE ip_keys SET auth=NULL,auth_at=NULL,
                              last=CASE WHEN last='ok' AND secret IS NOT NULL THEN 'unconfirmed'
                                        WHEN last='denied' THEN NULL ELSE last END
                              WHERE provider='proxycheck'""")
            # Public sources have status only. Only FILES entries may ever own a key.
            for name in ip_sources.NAMES:
                db.execute("INSERT OR IGNORE INTO ip_keys(provider) VALUES (?)", (name,))
                if name not in FILES:
                    continue
                item = _legacy(self.root / FILES[name])
                if item:
                    legacy[name] = item
                    # 'absent' means never configured. A removal has its own revision.
                    db.execute("""UPDATE ip_keys SET revision=?, secret=?, last=NULL, checked_at=NULL,
                               auth=NULL, auth_at=NULL, primary_error=NULL, elapsed_ms=NULL WHERE provider=?
                               AND revision='absent' AND secret IS NULL""", (*item, name))
        if not legacy:
            return
        # Verify the committed value over a new connection. A crash between commit and
        # cleanup can be retried, but a changed file or a conflicting key stays untouched.
        with self._connect() as db:
            for name, item in legacy.items():
                saved = db.execute("SELECT revision,secret FROM ip_keys WHERE provider=?", (name,)).fetchone()
                path = self.root / FILES[name]
                if saved and tuple(saved) == item and _legacy(path) == item:
                    try:
                        path.unlink()
                    except OSError:
                        pass  # Report the remaining file on the settings page.

    def snapshot(self):
        """Return private credentials and a separate allowlisted public view of the same read."""
        try:
            with self._connect() as db:
                rows = {r["provider"]: r for r in db.execute("""SELECT provider, revision, secret, last,
                         checked_at, auth, auth_at, retry_until, primary_error, elapsed_ms, reason, http_status FROM ip_keys""")}
        except (sqlite3.Error, OSError):
            rows = {}
        private, public = {}, {}
        for name in ip_sources.NAMES:
            row = rows.get(name)
            builtin = name not in FILES
            issue = None
            if (not row or not isinstance(row["retry_until"], (float, int))
                    or not math.isfinite(row["retry_until"])
                    or (builtin and row["secret"] is not None)
                    or (row["secret"] is not None and
                        (not isinstance(row["secret"], str) or not FORMAT.fullmatch(row["secret"])))):
                issue = "database"
            elif not builtin and os.path.lexists(self.root / FILES[name]):
                issue = "legacy"
            if issue:
                if builtin:
                    private[name] = ("builtin", "absent", "")
                    public[name] = {"state": "builtin", "revision": "absent", "storage_error": True}
                    continue
                private[name] = ("unsafe", "", "")
                public[name] = {"state": "unsafe", "revision": "", "issue": issue}
                continue
            state = "builtin" if builtin else "configured" if row["secret"] else "missing"
            private[name] = (state, row["revision"], row["secret"] or "")
            item = public[name] = {"state": state, "revision": row["revision"]}
            if row["last"] in OUTCOMES and name not in self.unsaved:
                item.update(last=row["last"], checked_at=row["checked_at"])
                if row["reason"] in ("anonymous_quota", "daily_quota", "rate_limit", "auth_invalid", "restricted"):
                    item["reason"] = row["reason"]
                if type(row["http_status"]) is int:
                    item["http_status"] = row["http_status"]
                if name == "proxycheck":
                    item["auth_confirmed"] = False
                if name == "ipapi" and row["primary_error"] in PRIMARY_ERRORS:
                    item["primary_error"] = row["primary_error"]
                if type(row["elapsed_ms"]) is int and row["elapsed_ms"] >= 0:
                    item["elapsed_ms"] = row["elapsed_ms"]
                if state == "configured" and row["auth"] in ("verified", "denied"):
                    item[row["auth"] + "_at"] = row["auth_at"]
            wait = row["retry_until"] - time.time()
            if wait > 0:
                item["retry_after"] = math.ceil(wait)
            if name in self.unsaved:
                item["storage_error"] = True
        return private, public

    def update(self, body):
        name = body.get("source")
        if not isinstance(name, str) or name not in FILES:
            raise ValueError
        remove = body.get("remove") is True
        if set(body) != {"source", "revision", "remove" if remove else "key"}:
            raise ValueError
        value = body.get("key")
        if not remove:
            if not isinstance(value, str) or not FORMAT.fullmatch(value.strip()):
                raise ValueError
            value = value.strip()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT revision,secret FROM ip_keys WHERE provider=?", (name,)).fetchone()
            if (not current or current["revision"] != body["revision"] or os.path.lexists(self.root / FILES[name])
                    or (current["secret"] is not None and
                        (not isinstance(current["secret"], str) or not FORMAT.fullmatch(current["secret"])))
                    or (remove and current["secret"] is None)):
                return False
            if value == current["secret"]:
                return True
            db.execute("""UPDATE ip_keys SET revision=?,secret=?,last=NULL,checked_at=NULL,auth=NULL,auth_at=NULL,
                       primary_error=NULL,elapsed_ms=NULL,reason=NULL,http_status=NULL
                           WHERE provider=?""", (secrets.token_urlsafe(24), value, name))
        self.unsaved.discard(name)
        return True

    def record(self, rows, credentials, *, manual_check=False):
        updates = {}
        for name, row in rows.items():
            if name not in credentials or row.get("cached") or not row.get("checked_at"):
                continue
            state, revision, _ = credentials[name]
            outcome = row["state"]
            if outcome not in OUTCOMES or state == "unsafe":
                continue
            if state == "missing" and not manual_check and not row.get("retry_after"):
                continue
            if state == "configured" and outcome == "ok" and (
                    name == "proxycheck" or row.get("basic") or row.get("key_unconfirmed")):
                outcome = "unconfirmed"
            primary = row.get("primary_error") if name == "ipapi" else None
            if primary not in PRIMARY_ERRORS:
                primary = None
            auth = None
            if state == "configured":
                if outcome == "ok" or (name == "radar" and outcome == "empty"):
                    auth = "verified"
                elif outcome == "denied" and not primary and row.get("reason") != "restricted":
                    auth = "denied"
            at = row["checked_at"]
            until = time.time() + row["retry_after"] if row.get("retry_after") else 0
            updates[name] = (outcome, at, auth, at if auth else None, until, primary, row.get("elapsed_ms"),
                             row.get("reason"), row.get("http_status"), name, revision)
        if not updates:
            return
        try:
            with self._connect() as db:
                # Network errors cannot overwrite authorization. A late response
                # cannot verify a replacement, even if the old key was re-added.
                db.executemany("""UPDATE ip_keys SET last=?,checked_at=?,auth=coalesce(?,auth),
                    auth_at=coalesce(?,auth_at),retry_until=max(retry_until,?),primary_error=?,elapsed_ms=?,
                    reason=?,http_status=? WHERE provider=? AND revision=?""", updates.values())
        except (OSError, sqlite3.Error):
            self.unsaved.update(updates)
        else:
            self.unsaved.difference_update(updates)
