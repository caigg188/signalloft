"""Shared request budgets, recovery and redacted diagnostics for online IP providers."""
from __future__ import annotations

import math
import threading
import time
from contextlib import closing

PROVIDERS = {"proxycheck", "ripe", "rir", "layer3", "ipfast", "ip2location", "ipsb"}
# Total per UTC day and the smaller share available for background checks.
BUDGET = {"proxycheck": (100, 75), "ipfast": (300, 200), "ip2location": (1000, 800)}
GAP = {"layer3": 2, "ipfast": 4, "ip2location": 1, "ipsb": 1}
TRANSIENT = {"timeout", "offline", "tls", "failed"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS ip_provider_health (
    provider TEXT PRIMARY KEY, failures INTEGER DEFAULT 0, next_at REAL DEFAULT 0,
    blocked TEXT DEFAULT '', trial_until INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ip_attempts (
    at INTEGER NOT NULL, batch TEXT NOT NULL, provider TEXT NOT NULL, state TEXT NOT NULL,
    http_status INTEGER, reason TEXT NOT NULL, retry_at INTEGER, auth_confirmed INTEGER, elapsed_ms INTEGER);
CREATE INDEX IF NOT EXISTS ip_attempt_at ON ip_attempts(at);
"""


class Gates:
    """One pool per server. Route and registration share the RIPEstat connection ceiling."""
    def __init__(self):
        self.slots = {p: threading.BoundedSemaphore(1) for p in PROVIDERS}
        self.slots["ripe"] = self.slots["rir"] = threading.BoundedSemaphore(2)


def reserve(history, provider, keyed, background, *, confirm=False, pause=None):
    """Short pacing waits release SQLite. Long waits skip the source, never the node."""
    while True:
        with closing(history._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            t = time.time()
            now, day = int(t), int(t // 86400)
            row = db.execute("SELECT * FROM ip_request_limits WHERE provider=?", (provider,)).fetchone()
            if row and row["until_at"] > now:
                return row["until_at"] - now
            health = db.execute("SELECT * FROM ip_provider_health WHERE provider=?", (provider,)).fetchone()
            if health and health["blocked"] and not confirm:
                return -1
            if health and health["trial_until"] > now:
                return health["trial_until"] - now
            used, auto = (row["used"], row["automatic"]) if row and row["day"] == day else (0, 0)
            # A saved proxycheck key alone is not evidence of a paid or registered request.
            if provider in BUDGET:
                total, share = BUDGET[provider]
                if used >= total or (background and auto >= share):
                    return (day + 1) * 86400 - now
            delay = min(GAP.get(provider, 0), health["next_at"] - t) if health else 0
            if delay <= 0:
                db.execute("INSERT OR REPLACE INTO ip_request_limits VALUES (?,0,?,?,?)",
                           (provider, day, used + 1, auto + int(background)))
                trial = now + 30 if health and health["failures"] >= 3 else 0
                db.execute("""INSERT INTO ip_provider_health(provider,next_at,trial_until) VALUES(?,?,?)
                              ON CONFLICT(provider) DO UPDATE SET
                              next_at=excluded.next_at,trial_until=excluded.trial_until""",
                           (provider, t + GAP.get(provider, 0), trial))
                return 0
        if not pause:
            return math.ceil(delay)
        pause(delay)


def cooldown(history, name, retry):
    with closing(history._connect()) as db, db:
        _cooldown(db, name, math.ceil(time.time() + max(1, retry)))


def _cooldown(db, name, until):
    db.execute("""INSERT INTO ip_request_limits(provider,until_at) VALUES(?,?)
                  ON CONFLICT(provider) DO UPDATE SET until_at=max(until_at,excluded.until_at)""",
               (name, until))


def reset_auth(history, name):
    with closing(history._connect()) as db, db:
        db.execute("UPDATE ip_provider_health SET blocked='' WHERE provider=? AND blocked='auth_invalid'", (name,))


def record(history, name, row, batch, start, *, confirm=False):
    now = math.ceil(time.time())
    state = row["state"]
    reason = row.get("reason") or ("" if state == "ok" else state)
    status = row.get("http_status") or (200 if name != "exit" and state in ("ok", "empty", "ambiguous") else None)
    retry = row.get("retry_after", 0)
    elapsed = round(1000 * (time.monotonic() - start))
    with closing(history._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if name in PROVIDERS:
            prior = db.execute("SELECT failures,blocked FROM ip_provider_health WHERE provider=?", (name,)).fetchone()
            failures, blocked = tuple(prior) if prior else (0, "")
            failures = failures + 1 if state in TRANSIENT else 0
            if failures >= 3:
                retry = max(600, retry)
            if state == "limited" and not retry:
                retry = 300
            if state == "denied":
                blocked = reason
            elif confirm and state in ("ok", "empty", "ambiguous"):
                blocked = ""
            db.execute("""UPDATE ip_provider_health SET failures=?,blocked=?,trial_until=0
                          WHERE provider=?""", (failures, blocked, name))
            if retry:
                _cooldown(db, name, now + retry)
                if state == "limited" and name in ("ripe", "rir"):
                    _cooldown(db, "ripe" if name == "rir" else "rir", now + retry)
        db.execute("INSERT INTO ip_attempts VALUES(?,?,?,?,?,?,?,?,?)",
                   (now, batch, name, state, status, reason, now + retry if retry else None,
                    row.get("auth_confirmed", False if name == "proxycheck" else None), elapsed))
