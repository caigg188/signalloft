"""Local Telegram profile snapshots. Fetch on demand, never from status or the scheduler."""

from __future__ import annotations

import threading
import time
from contextlib import closing

from . import telegram, tg_channel
from .reminders import Conflict

FRESH = 6 * 3600
RETRY = 5 * 60


class Profiles:
    def __init__(self, reminders):
        self.svc = reminders
        self.config = reminders.config
        # One bot and at most two recipients. Only duplicate lookups wait for one another.
        self.lookups = {i: threading.Lock() for i in (None, 0, 1)}

    def _bound(self, db, proof):
        channel = tg_channel.read(self.config, db)
        if (not channel.private or channel.broken or not channel.people
                or proof != self.svc.test_proof(channel)):
            raise Conflict("收件人已变化，请关闭并重新打开设置")
        return channel

    def _read(self, db, channel, index):
        cid, label = (None, "") if index is None else channel.people[index]
        key = tg_channel.profile_key(self.config, channel, cid)
        row = db.execute("SELECT * FROM telegram_profile_cache WHERE identity=?", (key,)).fetchone()
        entry = {"name": label, "username": channel.username if cid is None else "", "avatar": ""}
        if row:
            entry.update(name=row["name"] or label, username=row["username"], avatar=row["avatar"])
        if cid is not None:
            entry["id"] = cid
        return key, row, entry

    def contacts(self, body):
        if set(body) != {"proof"}:
            raise ValueError
        with closing(self.svc.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            channel = self._bound(db, body["proof"])
            # External credentials can change independently of a settings transaction.
            tg_channel.prune_profiles(self.config, db, channel)
            now = time.time()

            def snapshot(index):
                _, row, entry = self._read(db, channel, index)
                if not row or max(row["refresh_at"], row["retry_at"]) <= now:
                    entry["refresh"] = True
                return entry

            return {"bot": snapshot(None), "people": [snapshot(i) for i in range(len(channel.people))]}

    def fetch(self, action, body):
        required = {"proof", "index"} if action == "profile" else {"proof"}
        force = body.get("refresh", False)
        if set(body) - {"refresh"} != required or type(force) is not bool:
            raise ValueError
        index = body.get("index")
        if action == "profile" and (type(index) is not int or index not in (0, 1)):
            raise ValueError
        lock = self.lookups[index]
        if not lock.acquire(blocking=False):
            lock.acquire()
            force = False
        try:
            return self._fetch(body["proof"], index, force)
        finally:
            lock.release()

    def _fetch(self, proof, index, force):
        target = "bot" if index is None else "person"
        with closing(self.svc.connect()) as db:
            db.execute("BEGIN")
            channel = self._bound(db, proof)
            if index is not None and index >= len(channel.people):
                raise ValueError
            key, row, entry = self._read(db, channel, index)
            now = time.time()
            if row and row["retry_at"] > now:
                return {target: entry, "incomplete": True}
            if row and not force and row["refresh_at"] > now:
                return {target: entry}

        # Never hold a database transaction or the notification/pairing locks over the network.
        wait = 0
        try:
            data = telegram.profile(channel.token, entry.get("id"), self.config.get("fetch_proxy"))
        except telegram.BotError as exc:
            data = None
            if exc.code == 429:
                wait = exc.wait

        with closing(self.svc.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._bound(db, proof)
            complete = bool(data and data["avatar"] is not None)
            if data:
                entry.update(name=data["name"] or entry["name"], username=data["username"])
                if complete:
                    entry["avatar"] = data["avatar"]
                wait = data.get("retry_after", 0)
            now = int(time.time())
            db.execute(
                "INSERT OR REPLACE INTO telegram_profile_cache "
                "(identity,name,username,avatar,refresh_at,retry_at) VALUES(?,?,?,?,?,?)",
                (key, entry["name"], entry["username"], entry["avatar"],
                 now + (FRESH if complete else RETRY), now + wait if wait else 0),
            )
        return {target: entry, "incomplete": not complete}
