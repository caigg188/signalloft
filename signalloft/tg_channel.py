"""Local Telegram delivery channel shared by the web service and offline CLI."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import stat
import threading
import unicodedata
from contextlib import closing
from dataclasses import dataclass, replace

from . import telegram, util
from .config import history_db_path, state_dir

# The process already owns the SignalLoft writer lease. Serialize channel changes with
# individual sends, never keep a SQLite transaction open during a network request.
dispatch = threading.RLock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS telegram_config (
    id INTEGER PRIMARY KEY CHECK(id=1), reference TEXT, paused INTEGER, refresh INTEGER, google INTEGER);
CREATE TABLE IF NOT EXISTS telegram_event (
    topic TEXT, recipient TEXT, active INTEGER, state TEXT, updated INTEGER, retry_at INTEGER,
    PRIMARY KEY(topic, recipient)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS telegram_profile_cache (
    identity TEXT PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL, avatar TEXT NOT NULL,
    refresh_at INTEGER NOT NULL, retry_at INTEGER NOT NULL) WITHOUT ROWID;
"""


def digest(config, chat):
    return hmac.digest(str(config["server"]["ui_token"]).encode(), chat.encode(), "sha256").hex()


def profile_key(config, channel, cid):
    # Unlike a dialog proof, the key must survive a restart and reordering the same people.
    return digest(config, f"telegram-profile:{channel.token}:{cid or 'bot'}")


def prune_profiles(config, db, channel):
    if channel.broken or not channel.private or not channel.people:
        db.execute("DELETE FROM telegram_profile_cache")
        return
    active = [profile_key(config, channel, None)]
    active.extend(profile_key(config, channel, cid) for cid, _ in channel.people)
    db.execute("DELETE FROM telegram_profile_cache WHERE identity NOT IN ("
               + ",".join("?" for _ in active) + ")", active)


def label(value, fallback="私聊账号"):
    cleaned = unicodedata.normalize("NFKC", str(value)).strip()
    if re.fullmatch(r"[\w \-·]{1,32}", cleaned) and not re.search(r"\w{25}|\d{7,}", cleaned):
        return cleaned
    return fallback


@dataclass(frozen=True, repr=False)
class Channel:
    reference: str = "off"
    token: str = ""
    username: str = ""
    people: tuple = ()  # immutable (chat id, local label) pairs
    dedicated: bool = False
    paused: bool = False
    refresh: bool = False
    google: bool = False
    private: bool = True
    broken: bool = False

    @property
    def source(self):
        if self.reference in ("off", "external"):
            return self.reference
        return "managed"

    def targets(self, config):
        return {digest(config, cid): cid for cid, _ in self.people}

    def public(self):
        return {
            "source": self.source,
            "username": self.username,
            "dedicated": self.dedicated,
            "paused": self.paused,
            "refresh": self.refresh,
            "google": self.google,
            "private": self.private,
            "broken": self.broken,
            "people": [person_view(cid, name) for cid, name in self.people],
        }


def person_view(cid, name):
    return {"name": name, "suffix": cid[-4:] if len(cid) > 4 else "••"}


def directory(config):
    path = state_dir(config) / ".telegram-private"
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("unsafe Telegram directory")
    return path


def load_secret(config, reference):
    if not re.fullmatch(r"[a-f0-9]{32}", reference):
        raise ValueError
    path = directory(config) / reference
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_mode & 0o077
            or info.st_uid != os.getuid()
            or info.st_size > 8192
            or info.st_nlink != 1
        ):
            raise ValueError
        raw = json.loads(f.read())
    people = tuple((c, label(n)) for c, n in raw["people"])
    if not (
        len(people) in (1, 2)
        and len(set(c for c, _ in people)) == len(people)
        and all(telegram.valid_chat(c) for c, _ in people)
        and telegram.TOKEN.fullmatch(raw["token"])
        and re.fullmatch(r"[a-zA-Z0-9_]{5,32}", raw["username"])
        and type(raw["dedicated"]) is bool
    ):
        raise ValueError
    return Channel(reference, raw["token"], raw["username"], people, raw["dedicated"])


def read(config, db):
    row = db.execute("SELECT reference,paused,refresh,google FROM telegram_config WHERE id=1").fetchone()
    ref = row[0] if row else "external"
    if ref == "off":
        return Channel()
    if ref == "external":
        token, chats, private = telegram.external(config)
        if not chats:
            tg = config.get("tg", {})
            return Channel(broken=bool(tg.get("enabled") and tg.get("env_file")))
        channel = Channel(
            "external",
            token,
            people=tuple((c, f"私聊账号 {i + 1}") for i, c in enumerate(chats)),
            private=private,
            refresh=True,
            google=True,
        )
    else:
        try:
            channel = load_secret(config, ref)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return Channel(reference=ref, paused=True, broken=True)
    if row:
        return replace(channel, paused=bool(row[1]), refresh=bool(row[2]), google=bool(row[3]))
    return channel


def save(config, db, current, channel):
    """Publish an immutable key file by changing its reference and rules in one transaction."""
    ref = current.reference if channel.source == "managed" else channel.reference
    if channel.source == "managed" and (
        current.source != "managed"
        or channel.people != current.people
        or channel.username != current.username
        or channel.token != current.token
        or channel.dedicated != current.dedicated
    ):
        ref = secrets.token_hex(16)
        folder = directory(config)
        fd = os.open(folder / ref, os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(
                dict(
                    token=channel.token,
                    username=channel.username,
                    dedicated=channel.dedicated,
                    people=channel.people,
                ),
                f,
            )
            f.flush()
            os.fsync(f.fileno())
        check = load_secret(config, ref)
        if (check.people, check.token) != (channel.people, channel.token):
            raise ValueError
        parent = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    db.execute(
        "INSERT OR REPLACE INTO telegram_config VALUES(1,?,?,?,?)",
        (ref, channel.paused, channel.refresh, channel.google),
    )
    prune_profiles(config, db, channel)


def cleanup(config, db):
    """Run after commit or restart, under the single writer lease."""
    try:
        if not os.path.lexists(state_dir(config) / ".telegram-private"):
            return
        current = db.execute("SELECT reference FROM telegram_config WHERE id=1").fetchone()
        for path in directory(config).iterdir():
            if (
                re.fullmatch(r"[a-f0-9]{32}", path.name)
                and (not current or current[0] != path.name)
                and stat.S_ISREG(path.lstat().st_mode)
            ):
                path.unlink()
    except OSError:
        logging.getLogger(__name__).warning("Telegram credential cleanup deferred")


def alert(config, kind, topic, recovery, text, previously_active=False, last_at=None, *, retries=None, since=None):
    """Record failures and recoveries per recipient, including ambiguous deliveries."""
    try:
        with closing(sqlite3.connect(history_db_path(config), timeout=2)) as db:
            db.executescript(SCHEMA)
            key = kind + ":" + hashlib.sha256(topic.encode()).hexdigest()
            with dispatch, db:
                channel = read(config, db)
                if channel.paused or not getattr(channel, kind) or not channel.people:
                    if recovery:
                        db.execute("UPDATE telegram_event SET active=0 WHERE topic=?", (key,))
                    return recovery
                # Import the old shared incident exactly once, only for the legacy channel.
                if (
                    previously_active
                    and since is None
                    and channel.source == "external"
                    and not db.execute(
                        "SELECT 1 FROM telegram_event WHERE topic=? LIMIT 1", (key,)
                    ).fetchone()
                ):
                    stamp = int((util.parse_iso(last_at) or util.now()).timestamp())
                    db.executemany(
                        "INSERT INTO telegram_event VALUES(?,?,1,'sent',?,0)",
                        [(key, target, stamp) for target in channel.targets(config)],
                    )
            active = False
            for target, chat in channel.targets(config).items():
                with dispatch:
                    if channel != read(config, db):
                        if retries is not None:
                            retries.append(int(util.now().timestamp()) + 60)
                        return False
                    now = int(util.now().timestamp())
                    row = db.execute(
                        "SELECT active,state,updated,retry_at FROM telegram_event "
                        "WHERE topic=? AND recipient=?",
                        (key, target),
                    ).fetchone()
                    # active=1 if a notification might have arrived. 2 records a
                    # definitive refusal for this incident, without sending a recovery.
                    last, result, sent, retry_at = row or (0, "", now, 0)
                    if since is not None and sent < since:
                        last, result, retry_at = 0, "", 0
                    repeat = kind == "google" and (
                        now - sent >= 3600 * float(config.get("monitor", {}).get("alert_repeat_hours", 24))
                    )
                    if recovery and (last != 1 or (kind == "refresh" and result == "unknown")):
                        if last or result == "retry":
                            with db:
                                db.execute(
                                    "UPDATE telegram_event SET active=0,state='closed',retry_at=0 "
                                    "WHERE topic=? AND recipient=?",
                                    (key, target),
                                )
                        continue
                    if not recovery and last and result != "retry" and not repeat:
                        active = True
                        continue
                    if now < retry_at:
                        if retries is not None:
                            retries.append(retry_at)
                        active |= bool(last)
                        continue
                    with db:
                        db.execute(
                            "INSERT OR REPLACE INTO telegram_event VALUES(?,?,?,?,?,?)",
                            (key, target, not recovery, "unknown", now, 0),
                        )
                    outcome, delay = telegram.send_private(
                        channel.token, chat, text, config.get("fetch_proxy")
                    )
                    if outcome == "retry":
                        pending = last
                        if retries is not None:
                            retries.append(now + max(delay, 60))
                    elif recovery:
                        pending = 0
                    else:
                        pending = 2 if outcome == "failed" else 1
                    with db:
                        db.execute(
                            "UPDATE telegram_event SET active=?,state=?,retry_at=? WHERE topic=? AND recipient=?",
                            (
                                pending,
                                outcome,
                                now + max(delay, 60) if outcome == "retry" else 0,
                                key,
                                target,
                            ),
                        )
                    active |= bool(pending)
            return not active if recovery else active
    except (sqlite3.Error, OSError, ValueError):
        logging.getLogger(__name__).warning("Telegram alert unavailable")
        if retries is not None:
            retries.append(int(util.now().timestamp()) + 300)
        return False
