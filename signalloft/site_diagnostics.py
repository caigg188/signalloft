"""Scheduled website checks with persistent, bounded history.

Built-in sites stay in :mod:`signalloft.sites`.  This module owns the
user-defined sites, the lightweight SQLite history, and the staggered
schedule.  An actual HTTPS request still goes through ``sites.check`` so
runtime checks and scheduled checks share the same classification and
Clash routing path.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import re
import secrets
import socket
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from . import network, sites, util
from .config import history_db_path, mixed_port

log = logging.getLogger("signalloft.site_diagnostics")

INTERVALS = (30, 60, 120, 360)
DEFAULT_INTERVAL = 60
MAX_CUSTOM = 30
HISTORY_LIMIT = 24
RETENTION_DAYS = 7
CUSTOM_GROUP = "自选网站"
CUSTOM_PREFIX = "custom_"

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS site_diag_settings ("
    "key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS site_diag_sites ("
    "id TEXT PRIMARY KEY, label TEXT NOT NULL, host TEXT NOT NULL, path TEXT NOT NULL, "
    "auto INTEGER NOT NULL, created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS site_diag_checks ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, site_key TEXT NOT NULL, "
    "checked_at TEXT NOT NULL, payload TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS site_diag_checks_site_id "
    "ON site_diag_checks(site_key, id DESC)",
)


def _normalize_name(value, fallback):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError("请填写网站显示名")
    name = " ".join(value.split())
    if not name:
        name = fallback
    if not 1 <= len(name) <= 40 or any(not ch.isprintable() for ch in name):
        raise ValueError("网站显示名最多 40 个字")
    return name


def _normalize_url(value):
    """Accept only public HTTPS/443 URLs without credentials or query state."""
    if not isinstance(value, str):
        raise ValueError("请填写网站地址")
    value = value.strip()
    if not value or len(value) > 500 or any(ord(ch) < 32 or ch == "\\" for ch in value):
        raise ValueError("网站地址无效")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError("网站地址无效") from None
    if parts.scheme.lower() != "https" or not parts.netloc:
        raise ValueError("只支持 https:// 地址")
    if parts.username is not None or parts.password is not None:
        raise ValueError("网站地址不要带账号或密码")
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise ValueError("网站地址不要带查询参数或 # 片段")
    if port not in (None, 443):
        raise ValueError("只支持 443 端口")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError("网站地址无效")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("请填写公开域名，不要填写 IP 地址")
    try:
        host = host.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError:
        raise ValueError("请填写有效的公开域名") from None
    if (not host or len(host) > 253 or "." not in host
            or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa"))):
        raise ValueError("请填写有效的公开域名")
    if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
           for label in host.split(".")):
        raise ValueError("请填写有效的公开域名")
    path = parts.path or "/"
    if not path.startswith("/") or len(path) > 300:
        raise ValueError("网站路径无效")
    if any(ord(ch) < 33 or ord(ch) > 126 for ch in path):
        raise ValueError("网站路径只能包含英文字母、数字和常见符号")
    return host, path


class SiteDiagnostics:
    """One SQLite-backed scheduler and history shared by the server and UI."""

    def __init__(self, config: dict, *, now=None):
        self.config = config
        self.path = Path(history_db_path(config))
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.clock = now or time.time
        self._lock = threading.RLock()
        self._worker = threading.Lock()
        self._ensure()

    def _connect(self):
        return sqlite3.connect(str(self.path), timeout=8)

    def _ensure(self):
        with self._lock, closing(self._connect()) as db, db:
            for statement in _SCHEMA:
                db.execute(statement)
            for key, value in (("enabled", "1"), ("interval_minutes", str(DEFAULT_INTERVAL)),
                               ("anchor_at", repr(self.clock())), ("last_slot_id", "-1")):
                db.execute("INSERT OR IGNORE INTO site_diag_settings(key, value) VALUES(?,?)", (key, value))

    @staticmethod
    def _read_settings(db):
        raw = dict(db.execute("SELECT key, value FROM site_diag_settings"))
        try:
            enabled = raw.get("enabled", "1") == "1"
            interval = int(raw.get("interval_minutes", DEFAULT_INTERVAL))
            if interval not in INTERVALS:
                interval = DEFAULT_INTERVAL
            anchor = float(raw.get("anchor_at", "0"))
            last_slot_id = int(raw.get("last_slot_id", "-1"))
        except (TypeError, ValueError):
            enabled, interval, anchor, last_slot_id = True, DEFAULT_INTERVAL, 0.0, -1
        if anchor <= 0:
            anchor = time.time()
        return {"enabled": enabled, "interval_minutes": interval,
                "anchor_at": anchor, "last_slot_id": last_slot_id}

    @staticmethod
    def _write_setting(db, key, value):
        db.execute("INSERT INTO site_diag_settings(key, value) VALUES(?,?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def _reset_schedule(self, db):
        self._write_setting(db, "anchor_at", repr(self.clock()))
        self._write_setting(db, "last_slot_id", "-1")

    @staticmethod
    def _custom_rows(db):
        rows = db.execute("SELECT id, label, host, path, auto, created_at "
                          "FROM site_diag_sites ORDER BY created_at, rowid").fetchall()
        return [{"id": row[0], "name": row[1], "group": CUSTOM_GROUP, "host": row[2],
                 "path": row[3], "quick": False, "auto": bool(row[4]), "custom": True,
                 "created_at": row[5]} for row in rows]

    @staticmethod
    def _catalog(db):
        out = [{**item, "auto": True, "custom": False,
                "path": sites.SITES[item["id"]].path}
               for item in sites.catalog()]
        out.extend(SiteDiagnostics._custom_rows(db))
        return out

    @staticmethod
    def _eligible(site_rows):
        return [site for site in site_rows if site.get("auto")]

    @staticmethod
    def _round_plan(round_index, eligible):
        """Rotate groups and each group's sites; custom sites share the rotation."""
        buckets = {}
        for site in eligible:
            buckets.setdefault(site["group"], []).append(site)
        groups = list(buckets.values())
        if not groups:
            return []
        out = []
        for wave in range(max(len(group) for group in groups)):
            for offset in range(len(groups)):
                group = groups[(offset + round_index) % len(groups)]
                if wave < len(group):
                    out.append(group[(wave + round_index) % len(group)])
        return out

    def _slot_detail(self, anchor, period, round_index, position, eligible, plan):
        size = len(eligible)
        slot_length = period / size
        key = plan[position]["id"]
        digest = hashlib.blake2s(
            f"{anchor:.3f}:{round_index}:{position}:{key}".encode(), digest_size=4
        ).digest()
        jitter = int.from_bytes(digest, "big") / 2**32 * min(20.0, slot_length * .15)
        base = anchor + round_index * period + position * slot_length
        return {"key": key, "round_index": round_index, "position": position,
                "slot_id": round_index * size + position, "due_at": base + jitter}

    def _slot_at(self, now, settings, eligible):
        if not eligible:
            return None
        anchor = settings["anchor_at"]
        period = settings["interval_minutes"] * 60
        elapsed = max(0.0, now - anchor)
        round_index = int(elapsed // period)
        within = elapsed - round_index * period
        slot_length = period / len(eligible)
        position = min(len(eligible) - 1, max(0, int(within // slot_length)))
        plan = self._round_plan(round_index, eligible)
        if len(plan) != len(eligible):
            return None
        return self._slot_detail(anchor, period, round_index, position, eligible, plan)

    def _next_at(self, now, settings, eligible):
        if not settings["enabled"] or not eligible:
            return None
        slot = self._slot_at(now, settings, eligible)
        if slot is None:
            return None
        if slot["slot_id"] > settings["last_slot_id"]:
            return slot["due_at"]
        anchor = settings["anchor_at"]
        period = settings["interval_minutes"] * 60
        round_index, position = slot["round_index"], slot["position"] + 1
        if position >= len(eligible):
            round_index, position = round_index + 1, 0
        plan = self._round_plan(round_index, eligible)
        return self._slot_detail(anchor, period, round_index, position, eligible, plan)["due_at"]

    @staticmethod
    def _iso(timestamp):
        return datetime.fromtimestamp(timestamp, util.TZ).isoformat(timespec="seconds")

    def settings(self):
        with closing(self._connect()) as db:
            raw = self._read_settings(db)
        return {"enabled": raw["enabled"], "interval_minutes": raw["interval_minutes"]}

    def snapshot(self, *, now=None):
        now = self.clock() if now is None else now
        with closing(self._connect()) as db:
            settings = self._read_settings(db)
            catalog = self._catalog(db)
            history = {}
            for site in catalog:
                rows = db.execute(
                    "SELECT payload FROM site_diag_checks WHERE site_key=? ORDER BY id DESC LIMIT ?",
                    (site["id"], HISTORY_LIMIT),
                ).fetchall()
                values = []
                for (payload,) in reversed(rows):
                    try:
                        value = json.loads(payload)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(value, dict):
                        values.append(value)
                history[site["id"]] = values
            eligible = self._eligible(catalog)
            next_at = self._next_at(now, settings, eligible) if settings["enabled"] else None
        return {
            "ok": True,
            "settings": {
                "enabled": settings["enabled"],
                "interval_minutes": settings["interval_minutes"],
                "interval_options": list(INTERVALS),
                "next_at": self._iso(next_at) if next_at is not None else None,
            },
            "sites": [{"id": s["id"], "name": s["name"], "group": s["group"],
                       "host": s["host"], "path": s.get("path", "/"),
                       "quick": bool(s.get("quick")), "auto": bool(s.get("auto")),
                       "custom": bool(s.get("custom"))} for s in catalog],
            "history": history,
        }

    def is_site(self, key):
        if not isinstance(key, str) or not key:
            return False
        if key in sites.SITES:
            return True
        if not key.startswith(CUSTOM_PREFIX):
            return False
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM site_diag_sites WHERE id=?", (key,)).fetchone() is not None

    def check_site(self, key):
        if key in sites.SITES:
            return network.diagnose(self.config, key)
        if not isinstance(key, str) or not key.startswith(CUSTOM_PREFIX):
            raise ValueError("未知网站")
        with closing(self._connect()) as db:
            row = db.execute("SELECT label, host, path FROM site_diag_sites WHERE id=?", (key,)).fetchone()
        if row is None:
            raise ValueError("未知网站")
        site = sites.Site(label=row[0], group=CUSTOM_GROUP, host=row[1], path=row[2])
        return sites.check_site(self.config, site)

    def record(self, key, result, trigger):
        if not isinstance(result, dict):
            raise ValueError("检测结果无效")
        data = dict(result)
        if not data.get("checked_at"):
            data["checked_at"] = util.iso(datetime.fromtimestamp(self.clock(), util.TZ))
        data["trigger"] = trigger
        if data.get("state") == "proxy":
            return data  # a missing local listener is not a website result
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        cutoff = util.iso(datetime.fromtimestamp(self.clock(), util.TZ) - timedelta(days=RETENTION_DAYS))
        with self._lock, closing(self._connect()) as db, db:
            db.execute("INSERT INTO site_diag_checks(site_key, checked_at, payload) VALUES(?,?,?)",
                       (key, str(data["checked_at"]), payload))
            db.execute("DELETE FROM site_diag_checks WHERE checked_at < ?", (cutoff,))
        return data

    def _latest(self, db, key):
        row = db.execute(
            "SELECT payload FROM site_diag_checks WHERE site_key=? ORDER BY id DESC LIMIT 1", (key,)
        ).fetchone()
        if not row:
            return None
        try:
            value = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    @staticmethod
    def _retry_wait(last, now):
        try:
            retry = int((last or {}).get("retry_after") or 0)
        except (TypeError, ValueError):
            return False
        if retry <= 0:
            return False
        when = util.parse_iso((last or {}).get("checked_at"))
        return bool(when and when.timestamp() + retry > now)

    @staticmethod
    def _port_ready(port):
        if port is None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.4):
                return True
        except OSError:
            return False

    def tick(self, runner, *, now=None):
        """Start at most one due check.  Missed slots are skipped, not backfilled."""
        if not callable(runner):
            return False
        now = self.clock() if now is None else now
        try:
            with closing(self._connect()) as db:
                settings = self._read_settings(db)
                if not settings["enabled"]:
                    return False
                catalog = self._catalog(db)
                eligible = self._eligible(catalog)
                slot = self._slot_at(now, settings, eligible)
                if slot is None or slot["slot_id"] <= settings["last_slot_id"]:
                    return False
                if now < slot["due_at"] or self._retry_wait(self._latest(db, slot["key"]), now):
                    return False
            if not self._port_ready(mixed_port(self.config)):
                return False
            if not self._worker.acquire(blocking=False):
                return False
            try:
                thread = threading.Thread(
                    target=self._run_slot, args=(slot, runner), daemon=True,
                    name="signalloft-site-diagnostics",
                )
                thread.start()
            except Exception:
                self._worker.release()
                raise
            return True
        except sqlite3.Error:
            log.warning("site diagnostics storage unavailable")
            return False

    def _run_slot(self, slot, runner):
        completed = False
        try:
            try:
                result = runner(slot["key"])
            except Exception:
                log.exception("scheduled site check failed")
                completed = True
            else:
                if result is not None and result.get("state") != "proxy":
                    try:
                        self.record(slot["key"], result, "auto")
                    except (sqlite3.Error, OSError, ValueError):
                        log.warning("could not save scheduled site check")
                    completed = True
        finally:
            if completed:
                self._mark_slot(slot["slot_id"])
            self._worker.release()

    def _mark_slot(self, slot_id):
        try:
            with self._lock, closing(self._connect()) as db, db:
                row = db.execute("SELECT value FROM site_diag_settings WHERE key='last_slot_id'").fetchone()
                try:
                    current = int(row[0]) if row else -1
                except (TypeError, ValueError):
                    current = -1
                if slot_id > current:
                    self._write_setting(db, "last_slot_id", str(slot_id))
        except sqlite3.Error:
            log.warning("could not advance site diagnostics schedule")

    def update_settings(self, enabled, interval_minutes):
        if type(enabled) is not bool:
            raise ValueError("自动巡检开关无效")
        if type(interval_minutes) is not int or interval_minutes not in INTERVALS:
            raise ValueError("请选择有效的巡检频率")
        now = self.clock()
        with self._lock, closing(self._connect()) as db, db:
            old = self._read_settings(db)
            if old["enabled"] != enabled or old["interval_minutes"] != interval_minutes:
                self._write_setting(db, "enabled", "1" if enabled else "0")
                self._write_setting(db, "interval_minutes", str(interval_minutes))
                self._reset_schedule(db)
        return self.snapshot(now=now)

    def add_site(self, name, url, auto):
        if type(auto) is not bool:
            raise ValueError("自动检测选项无效")
        host, path = _normalize_url(url)
        display = _normalize_name(name, host)
        now = self.clock()
        with self._lock, closing(self._connect()) as db, db:
            count = db.execute("SELECT COUNT(*) FROM site_diag_sites").fetchone()[0]
            if count >= MAX_CUSTOM:
                raise ValueError(f"自选网站最多 {MAX_CUSTOM} 个")
            for key, built in sites.SITES.items():
                if (built.host.lower(), built.path or "/") == (host, path):
                    raise ValueError("这个网站已经在列表里了")
            if db.execute("SELECT 1 FROM site_diag_sites WHERE host=? AND path=?", (host, path)).fetchone():
                raise ValueError("这个网站已经在列表里了")
            site_id = CUSTOM_PREFIX + secrets.token_hex(5)
            created_at = util.iso(datetime.fromtimestamp(now, util.TZ))
            db.execute("INSERT INTO site_diag_sites(id,label,host,path,auto,created_at) VALUES(?,?,?,?,?,?)",
                       (site_id, display, host, path, 1 if auto else 0, created_at))
            if auto:
                self._reset_schedule(db)
        return self.snapshot(now=now)

    def _custom(self, db, site_id):
        row = db.execute("SELECT id, label, host, path, auto FROM site_diag_sites WHERE id=?",
                         (site_id,)).fetchone()
        if row is None:
            raise ValueError("没有这个自选网站")
        return {"id": row[0], "name": row[1], "host": row[2], "path": row[3], "auto": bool(row[4])}

    def set_auto(self, site_id, auto):
        if type(auto) is not bool or not isinstance(site_id, str):
            raise ValueError("自选网站参数无效")
        now = self.clock()
        with self._lock, closing(self._connect()) as db, db:
            row = self._custom(db, site_id)
            if row["auto"] != auto:
                db.execute("UPDATE site_diag_sites SET auto=? WHERE id=?", (1 if auto else 0, site_id))
                self._reset_schedule(db)
        return self.snapshot(now=now)

    def remove_site(self, site_id):
        if not isinstance(site_id, str):
            raise ValueError("自选网站参数无效")
        now = self.clock()
        with self._lock, closing(self._connect()) as db, db:
            row = self._custom(db, site_id)
            db.execute("DELETE FROM site_diag_sites WHERE id=?", (site_id,))
            db.execute("DELETE FROM site_diag_checks WHERE site_key=?", (site_id,))
            if row["auto"]:
                self._reset_schedule(db)
        return self.snapshot(now=now)
