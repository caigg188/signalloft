"""Fifteen-day local archive. IP intelligence and per-node observations have separate clocks."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from contextlib import closing

from . import ip_exits, network, util
from .config import history_db_path

LIFETIME = 15 * 86400
PAGE_SIZE = 64
RISK_SIGNALS = {"abuser", "fraud", "scam", "compromised", "blocklist", "scraper", "proxy",
                "public_proxy", "tor", "vpn", "anonymous", "relay", "hosting"}
SCHEMA = ip_exits.SCHEMA + """
CREATE TABLE IF NOT EXISTS ip_reports (
    ip TEXT PRIMARY KEY, handle TEXT UNIQUE NOT NULL, checked INTEGER NOT NULL,
    node_key TEXT, report TEXT NOT NULL, pending TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ip_node_checks (
    node_key TEXT PRIMARY KEY, ip TEXT NOT NULL, observed INTEGER NOT NULL, observation TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ip_reports_recent ON ip_reports(checked);
CREATE INDEX IF NOT EXISTS ip_checks_exit ON ip_node_checks(ip);
"""


def _pending(previous, providers):
    # Keep unresolved positive evidence through partial outages, without retaining an older report.
    for provider in providers:
        if provider["state"] != "ok":
            continue
        name = provider["id"]
        flags = set(previous.get(name, []))
        for flag, value in (provider.get("signals") or {}).items():
            if flag not in RISK_SIGNALS:
                continue
            if value is True:
                flags.add(flag)
            elif value is False:
                flags.discard(flag)
        if flags:
            previous[name] = sorted(flags)
        else:
            previous.pop(name, None)
    return previous


def _dump(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _prune(db, cutoff):
    db.execute("DELETE FROM ip_attempts WHERE at<=?", (cutoff,))
    db.execute("DELETE FROM ip_node_checks WHERE observed<=?", (cutoff,))
    db.execute("DELETE FROM ip_reports WHERE checked<=?", (cutoff,))


class History:
    def __init__(self, config, store=None):
        self.config = config
        self.path = history_db_path(config)
        self.revision = secrets.token_urlsafe(16)
        self.ready = False
        self.store = store
        self.lock = store.lock if store else threading.RLock()
        self.version = None
        self.nodes = {}

    def sync(self):
        """Called under the publication lock. Never infer removal from a failed file read."""
        with self.lock:
            if not self.store:
                return ip_exits.inventory(self.config, network._profile(self.config), {})
            state = self.store.state
            index = state.get("usage_index") or {}
            version = (state.get("profile_hash"), state.get("ip_instances", {}))
            if version == self.version:
                return self.nodes
            doc, digest = network._read_profile(self.config)
            if not digest and not version[0] and not state.get("profile", {}).get("sources"):
                nodes = {}
            elif digest and digest == version[0] and (not index or index.get("hash") == digest) and doc.get("proxies"):
                nodes = ip_exits.inventory(self.config, doc, state)
            else:
                return {}
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                ip_exits.reconcile(db, nodes)
            self.nodes, self.version = nodes, version
            self.changed()
            return nodes

    def changed(self):
        self.revision = secrets.token_urlsafe(16)

    def node_key(self, ref):
        return next((key for key, row in self.sync().items() if row[0] == ref), None)

    def observed(self, key, ref, data):
        # A confirmed manual exit survives even if all intelligence providers fail.
        ips = {e["ip"] for e in data["echoes"] + data.get("after", []) if e.get("ip")}
        if len(ips) != 1 or data.get("binding") != "stable":
            return
        ts = int(util.parse_iso(data["observed_at"]).timestamp())
        with self.lock:
            if self.node_key(ref) != key:
                return
            with closing(self._connect()) as db, db:
                ip_exits.bind(db, key, ips.pop(), ts, ts + ip_exits.PERIOD)
            self.changed()

    def _connect(self):
        if not self.ready:
            if not self.path.exists():
                self.path.touch(mode=0o600, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=2)) as db:
                db.executescript(SCHEMA)
            self.ready = True
        db = sqlite3.connect(self.path, timeout=2)
        db.row_factory = sqlite3.Row
        return db

    def prune(self):
        with closing(self._connect()) as db, db:
            _prune(db, int(time.time()) - LIFETIME)
            changed = db.total_changes
        if changed:
            self.revision = secrets.token_urlsafe(16)

    def save(self, result, raw=None, *, retry=False, expected=None):
        with self.lock:
            key = None
            if raw:
                key = (self.node_key(result["observation"]["node_ref"]) if self.store
                       else ip_exits.legacy_key(raw))
                if not key or (expected is not None and expected != key):
                    return None
            return self._save(result, key, retry=retry)

    def _save(self, result, node_key, *, retry):
        ip = result["ip"]
        checked = int(util.parse_iso(result["checked_at"]).timestamp())
        measured_node = node_key
        report = dict(result)
        observation = result.get("observation")
        observed = util.parse_iso(observation.get("observed_at")) if observation else None
        observed_at = int(observed.timestamp()) if observed else checked
        if observation:
            # The short-lived observation ID and process-specific probe reference are not data.
            report["observation"] = {k: observation[k] for k in
                                     ("echoes", "after", "binding", "checks", "observed_at") if k in observation}
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            _prune(db, int(time.time()) - LIFETIME)
            old = db.execute("SELECT * FROM ip_reports WHERE ip=?", (ip,)).fetchone()
            if retry and old:
                # Updating one provider must not reassign a shared IP or renew an old observation.
                prior = json.loads(old["report"])
                report = {**prior, "providers": result["providers"], "asns": result["asns"],
                          "cached": result["cached"]}
                checked, node_key = old["checked"], old["node_key"]
            elif retry:
                return None
            elif old and old["checked"] > checked:
                return None
            pending = _pending(json.loads(old["pending"]) if old else {}, result["providers"])
            handle = secrets.token_urlsafe(16)
            db.execute("INSERT OR REPLACE INTO ip_reports VALUES (?,?,?,?,?,?)",
                       (ip, handle, checked, node_key, _dump(report), _dump(pending)))
            if measured_node and not retry and ip_exits.bind(
                    db, node_key, ip, observed_at, observed_at + ip_exits.PERIOD,
                    "ok" if observation.get("binding") == "stable" else "multiple"):
                db.execute("""INSERT INTO ip_node_checks VALUES (?,?,?,?)
                    ON CONFLICT(node_key) DO UPDATE SET ip=excluded.ip, observed=excluded.observed,
                    observation=excluded.observation WHERE excluded.observed>=ip_node_checks.observed""",
                           (node_key, ip, observed_at, _dump(report["observation"])))
            ip_exits.update_network(db, ip, report["providers"], checked, report.get("asns"))
        self.revision = secrets.token_urlsafe(16)
        info = {"id": handle, "pending": pending, "expires": checked + LIFETIME}
        if measured_node:
            info["node_expires"] = min(observed_at, checked) + LIFETIME
        return info

    def page(self, before=None, *, basic=False):
        # Keyset pagination bounds each response without evicting still-valid reports.
        cutoff = int(time.time()) - LIFETIME
        refs = {k: v[0] for k, v in self.sync().items()}
        revision = self.revision
        with closing(self._connect()) as db, db:
            db.execute("BEGIN")
            summary = ip_exits.public(db, refs) if before is None else None
            if basic:
                return {"summary": summary, "revision": revision}
            rows = db.execute("""SELECT * FROM ip_reports WHERE checked>?
                AND (? IS NULL OR (checked, rowid) < (SELECT checked, rowid FROM ip_reports WHERE handle=?))
                ORDER BY checked DESC, rowid DESC LIMIT ?""", (cutoff, before, before, PAGE_SIZE + 1)).fetchall()
            page = rows[:PAGE_SIZE]
            entries = {}
            if page:
                for row in page:
                    report = json.loads(row["report"])
                    obs = report.get("observation")
                    kind = "node" if row["node_key"] else "web" if obs else "manual"
                    if obs:
                        obs["node_ref"] = refs.get(row["node_key"])
                    entries[row["ip"]] = {
                        "id": row["handle"], "kind": kind, "report": report, "nodes": [],
                        "expires": row["checked"] + LIFETIME, "pending": json.loads(row["pending"]),
                    }
                marks = ",".join("?" for _ in page)
                for row in db.execute(f"SELECT * FROM ip_node_checks WHERE observed>? AND ip IN ({marks})",
                                      (cutoff, *entries)):
                    ref = refs.get(row["node_key"])
                    if ref:
                        obs = json.loads(row["observation"])
                        entries[row["ip"]]["nodes"].append({
                            "observation": {**obs, "node_ref": ref}, "expires": row["observed"] + LIFETIME,
                        })
        return {"entries": list(entries.values()), "summary": summary, "revision": revision,
                "before": page[-1]["handle"] if len(rows) > PAGE_SIZE else None}
