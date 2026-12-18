"""Per-subscription Telegram reminders. All times and calendar days use Beijing time."""
from __future__ import annotations

import datetime as dt
import hmac
import json
import secrets
import logging
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass

from . import telegram, tg_channel, util
from .config import history_db_path, load_sources

log = logging.getLogger("signalloft.reminders")
DEFAULTS = {"enabled": False, "expiry": True, "days": [7, 3], "traffic": True, "percent": 5}
SCHEMA = """
CREATE TABLE IF NOT EXISTS reminder_config (
  id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER, settings TEXT, test_at INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS reminder_low (
  source TEXT PRIMARY KEY, event TEXT, threshold INTEGER, high_at TEXT);
CREATE TABLE IF NOT EXISTS reminder_receipt (
  source TEXT, event TEXT, recipient TEXT, state TEXT, attempts INTEGER, retry_at INTEGER,
  updated INTEGER, PRIMARY KEY(source,event,recipient)) WITHOUT ROWID;
"""


class Conflict(Exception):
    """A stale settings revision, missing channel, or test cooldown."""


def validate(data):
    if not isinstance(data, dict) or set(data) != DEFAULTS.keys():
        raise ValueError
    if any(type(data[k]) is not bool for k in ("enabled", "expiry", "traffic")):
        raise ValueError
    days, pct = data["days"], data["percent"]
    if (not isinstance(days, list) or not 1 <= len(days) <= 3
            or not all(type(n) is int and 1 <= n <= 90 for n in days)
            or len(set(days)) != len(days) or type(pct) is not int or not 1 <= pct <= 99
            or data["enabled"] and not (data["expiry"] or data["traffic"])):
        raise ValueError
    return {**data, "days": sorted(days, reverse=True)}


@dataclass(frozen=True)
class Snapshot:
    sid: str
    label: str
    at: dt.datetime
    expires: dt.datetime | None
    left: int | None
    total: int | None


def snapshot(src, info, now):
    at = util.parse_iso(info.get("last_success_at"))
    next_refresh = util.parse_iso(info.get("next_refresh_at"))
    if (not info.get("ok") or info.get("stale") or not at or not at.tzinfo
            or (next_refresh and next_refresh.tzinfo and now >= next_refresh)
            or not at <= now < at + dt.timedelta(hours=float(src["refresh_hours"]))):
        return None
    usage = info.get("usage") or {}
    expiry = usage.get("expire")
    expires = None
    if type(expiry) is int and expiry > 0:
        try:
            expires = dt.datetime.fromtimestamp(expiry, util.TZ)
        except (OverflowError, OSError, ValueError):
            pass
    total, up, down = (usage.get(k) for k in ("total", "upload", "download"))
    left = None
    if all(type(n) is int and 0 <= n < 2**63 for n in (total, up, down)) and total:
        left = max(total - up - down, 0)
    # Never pass a raw URL, markup, line break or bidi control through from a label.
    label = tg_channel.label(src["label"], "订阅 " + util.sha256_text(src["id"])[:6])
    return Snapshot(src["id"], label, at.astimezone(util.TZ), expires, left, total)


def expiry_plan(s, days, now):
    if not s.expires or s.expires <= now:
        return None, None
    morning = s.expires.replace(hour=9, minute=0, second=0, microsecond=0)
    due = None
    for day in days:  # Descending offsets. Only return the most urgent missed reminder.
        when = morning - dt.timedelta(days=day)
        if when > now:
            return due, when
        due = f"expiry:{s.expires.date()}:{day}"
    return due, None


def quota_event(db, s, settings, apply):
    if s.left is None:
        return None
    row = db.execute("SELECT * FROM reminder_low WHERE source=?", (s.sid,)).fetchone()
    stamp = util.iso(s.at)
    if row:
        # Recovery is relative to the original threshold, never a settings edit.
        pct = row["threshold"]
        high = s.left * 100 > pct * s.total
        if high and (s.left * 100 >= min(100, pct + 2) * s.total
                     or row["high_at"] and stamp > row["high_at"]):
            if apply:
                db.execute("DELETE FROM reminder_low WHERE source=?", (s.sid,))
            row = None
        elif apply and row["high_at"] != (stamp if high else None):
            db.execute("UPDATE reminder_low SET high_at=? WHERE source=?", (stamp if high else None, s.sid))
    threshold = settings["percent"]
    if not settings["traffic"] or not settings["enabled"] or s.left * 100 > threshold * s.total:
        return None
    if row:
        return row["event"]
    event = "low:" + stamp
    if apply:
        db.execute("INSERT INTO reminder_low VALUES(?,?,?,NULL)", (s.sid, event, threshold))
    return event


def gib(n):
    return "<0.01" if 0 < n < 0.01 * 2**30 else f"{n / 2**30:.2f}".rstrip("0").rstrip(".")


def message(s, events, now):
    expiry = any(k.startswith("expiry:") for k in events)
    traffic = any(k.startswith("low:") for k in events)
    headline, detail = [], []
    if expiry:
        days = (s.expires.date() - now.date()).days
        headline.append({0: "今天到期", 1: "明天到期"}.get(days, f"{days} 天后到期"))
        detail.append(f"{s.expires:%m 月 %d 日 %H:%M} 到期" + ("" if traffic else "，请及时续费"))
    if traffic:
        ratio = s.left * 100 / s.total
        label = "<0.1%" if 0 < ratio < 0.1 else f"{ratio:.1f}".removesuffix(".0") + "%"
        headline.append("剩余 " + label if s.left else "流量已用尽")
        detail.append(f"剩余 {gib(s.left)} / {gib(s.total)} GiB · {s.at:%m-%d %H:%M} 更新")
    icon = "⚠️" if expiry and traffic else "⏳" if expiry else "📉"
    return "\n".join([f"{icon} {s.label} · " + "，".join(headline), *detail, "SignalLoft · 北京时间"])


def eligible(db, sid, events, target, ts):
    """A receipt applies to one condition and one target, even in a combined message."""
    pending = {}
    for event in events:
        if not event:
            continue
        if event.startswith("expiry:"):
            prefix, day = event.rsplit(":", 1)
            urgent = db.execute("SELECT event FROM reminder_receipt WHERE source=? AND recipient=? "
                                "AND event LIKE ?", (sid, target, prefix + ":%"))
            if any(int(r[0].rsplit(":", 1)[1]) < int(day) for r in urgent):
                continue  # Removing the 3-day option must never replay a missed 7-day alert.
        row = db.execute("SELECT state,attempts,retry_at FROM reminder_receipt "
                         "WHERE source=? AND event=? AND recipient=?", (sid, event, target)).fetchone()
        if not row:
            pending[event] = 1
        elif row["state"] == "retry" and row["retry_at"] <= ts:
            pending[event] = row["attempts"] + 1
    return pending


def record(db, sid, target, pending, state, ts, delay=0):
    for event, attempt in pending.items():
        retry_at = 0
        result = state
        if result == "retry":
            if attempt >= 6:
                result = "failed"
            else:
                retry_at = ts + max(delay, min(3600, 60 * 2 ** (attempt - 1)))
        db.execute("INSERT OR REPLACE INTO reminder_receipt VALUES(?,?,?,?,?,?,?)",
                   (sid, event, target, result, attempt, retry_at, ts))


class Reminders:
    def __init__(self, config, store):
        self.config, self.store = config, store
        self.path = history_db_path(config)
        self.worker = threading.Lock()
        self.testing = threading.Lock()
        self.test_key = secrets.token_bytes(32)
        self.pruned_on = None

    def connect(self):
        db = sqlite3.connect(self.path, timeout=2)
        db.row_factory = sqlite3.Row
        return db

    def initialize(self):
        self.path.touch(mode=0o600, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript(SCHEMA + tg_channel.SCHEMA)
            tg_channel.cleanup(self.config, db)
            if db.execute("SELECT 1 FROM telegram_profile_cache LIMIT 1").fetchone():
                tg_channel.prune_profiles(self.config, db, tg_channel.read(self.config, db))
            db.execute("INSERT OR IGNORE INTO reminder_config(id,revision,settings) VALUES(1,0,?)",
                       (json.dumps(DEFAULTS),))

    def channel(self):
        with closing(self.connect()) as db:
            channel = tg_channel.read(self.config, db)
        if not channel.private or channel.paused:
            return "", {}
        return channel.token, channel.targets(self.config)

    @staticmethod
    def settings(db):
        row = db.execute("SELECT revision,settings FROM reminder_config WHERE id=1").fetchone()
        if not row:
            raise ValueError("missing reminder settings")
        return row["revision"], validate(json.loads(row["settings"]))

    def test_proof(self, channel):
        # An external env file can change without a settings revision.
        payload = json.dumps([channel.token, channel.people]).encode()
        return hmac.digest(self.test_key, payload, "sha256").hex()

    def info(self):
        try:
            with closing(self.connect()) as db:
                db.execute('BEGIN')
                channel = tg_channel.read(self.config, db)
                targets = channel.targets(self.config) if channel.private else {}
                version, prefs = self.settings(db)
                last = []
                for key in targets:
                    row = db.execute("SELECT state,updated,retry_at FROM reminder_receipt "
                                     "WHERE recipient=? UNION ALL SELECT state,updated,retry_at FROM telegram_event "
                                     "WHERE recipient=? ORDER BY updated DESC LIMIT 1",
                                     (key, key)).fetchone()
                    last.append(dict(row) if row else None)
                return {"revision": version, "settings": prefs, "ready": bool(targets),
                        "channel": channel.public(), "last": last, "testProof": self.test_proof(channel)}
        except (sqlite3.Error, ValueError, OSError):
            return {"unavailable": True}

    def preview(self, prefs, targets=None):
        now = util.now()
        if targets is None:
            _, targets = self.channel()
        counts = dict.fromkeys(targets, 0)
        states = self.store.state["sources"]
        upcoming, missing = [], []
        with closing(self.connect()) as db:
            for src in load_sources(self.config):
                if src.get("kind") == "manual":
                    continue
                s = snapshot(src, states.get(src["id"], {}), now)
                if not s:
                    missing.append(f"{src['label']} 待刷新")
                    continue
                if s.expires and s.expires <= now:
                    continue
                due, when = expiry_plan(s, prefs["days"], now)
                if prefs["expiry"] and not s.expires:
                    missing.append(f"{src['label']} 未提供到期时间")
                if prefs["traffic"] and s.left is None:
                    missing.append(f"{src['label']} 额度未知")
                if when and prefs["expiry"]:
                    upcoming.append((when, s.label))
                flow = quota_event(db, s, prefs, False)
                events = [due if prefs["expiry"] else None, flow]
                for target in targets:
                    if prefs["enabled"] and eligible(db, s.sid, events, target, int(now.timestamp())):
                        counts[target] += 1
        first = min(upcoming) if upcoming else None
        return {"counts": list(counts.values()), "missing": missing,
                "next": f"{first[1]}　{first[0]:%m/%d %H:%M}" if first else ""}

    def change(self, action, body):
        with closing(self.connect()) as db:
            if tg_channel.read(self.config, db).source == "managed":
                raise Conflict("请刷新页面后使用 Telegram 通知管理")
        if action == "test":
            if body != {"confirm": True} or body["confirm"] is not True:
                raise ValueError
            return {"results": self.test()}
        if (action not in ("settings", "preview") or set(body) != {"settings", "revision"}
                or type(body["revision"]) is not int):
            raise ValueError
        prefs = validate(body["settings"])
        with closing(self.connect()) as db, db:
            if action == "settings":
                db.execute("BEGIN IMMEDIATE")
            version, _ = self.settings(db)
            if version != body["revision"]:
                raise Conflict("设置已在其他窗口更新，请重新打开")
            if action == "preview":
                return self.preview(prefs)
            if prefs["enabled"] and not self.channel()[1]:
                raise Conflict("请先连接 Telegram 并验证收件人")
            db.execute("UPDATE reminder_config SET settings=?, revision=revision+1 WHERE id=1",
                       (json.dumps(prefs),))
        return {"reminders": self.info()}

    def test(self, previous=None, channel=None):
        if not self.testing.acquire(blocking=False):
            raise Conflict("测试发送中")
        try:
            if channel is None:
                with closing(self.connect()) as db:
                    channel = tg_channel.read(self.config, db)
            token, targets = channel.token, channel.targets(self.config)
            if not targets or not channel.private:
                raise Conflict("请先连接 Telegram 并验证收件人")
            with closing(self.connect()) as db, db:
                ts = int(util.now().timestamp())
                if not db.execute("UPDATE reminder_config SET test_at=? WHERE test_at<=?", (ts, ts - 60)).rowcount:
                    raise Conflict("每分钟可测试一次，请稍后再试")
            text = f"✅ SignalLoft · 订阅提醒测试\n这是一条测试消息 · {util.now():%m-%d %H:%M}（北京时间）"
            return [previous[i] if previous and previous[i] not in ("failed", "retry")
                    else telegram.send_private(token, chat, text, self.config.get("fetch_proxy"))[0]
                    for i, chat in enumerate(targets.values())]
        finally:
            self.testing.release()

    def prune(self, db, now):
        if self.pruned_on == now.date():
            return
        # Keep deduplication keys for live periods, even beyond the receipt retention window.
        with db:
            db.execute("""
                DELETE FROM reminder_receipt AS r WHERE updated < ?
                AND NOT (event LIKE 'expiry:%' AND substr(event,8,10) >= ?)
                AND NOT EXISTS (SELECT 1 FROM reminder_low l WHERE l.source=r.source AND l.event=r.event)
            """, (int(now.timestamp()) - 30 * 86400, now.date().isoformat()))
        self.pruned_on = now.date()

    def start(self, refresher):
        if not self.worker.acquire(blocking=False):
            return

        def run():
            try:
                self.check(refresher)
            except Exception as exc:
                log.error("subscription reminders unavailable (%s)", type(exc).__name__)
            finally:
                self.worker.release()

        threading.Thread(target=run, name="subscription-alerts", daemon=True).start()

    def check(self, refresher):
        with closing(self.connect()) as db:
            self.prune(db, util.now())
            _, prefs = self.settings(db)
            if not prefs["enabled"] and not db.execute("SELECT 1 FROM reminder_low LIMIT 1").fetchone():
                return
            token, targets = self.channel()
            for src in load_sources(self.config):
                if src.get("kind") == "manual":
                    continue
                if refresher.running:
                    return
                now = util.now()
                s = snapshot(src, self.store.state["sources"].get(src["id"], {}), now)
                if not s:
                    continue
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    version, prefs = self.settings(db)
                    expired = s.expires and s.expires <= now
                    flow = quota_event(db, s, {**prefs, "enabled": prefs["enabled"] and not expired}, True)
                    if not prefs["enabled"] or expired:
                        continue
                    due = expiry_plan(s, prefs["days"], now)[0] if prefs["expiry"] else None
                if not (flow or due):
                    continue
                for key, chat in targets.items():
                    with tg_channel.dispatch:
                        now = util.now()
                        if (refresher.running or (token, targets) != self.channel()
                                or snapshot(src, self.store.state["sources"].get(s.sid, {}), now) != s
                                or s.expires and s.expires <= now):
                            break
                        ts = int(now.timestamp())
                        with db:
                            db.execute("BEGIN IMMEDIATE")
                            if self.settings(db)[0] != version:
                                return
                            pending = eligible(db, s.sid, (due, flow), key, ts)
                            if not pending:
                                continue
                            # Crash between dispatch and commit leaves an ambiguous receipt, never an automatic replay.
                            record(db, s.sid, key, pending, "unknown", ts)
                        result, delay = telegram.send_private(token, chat, message(s, pending, now),
                                                              self.config.get("fetch_proxy"))
                        with db:
                            record(db, s.sid, key, pending, result, int(util.now().timestamp()), delay)
