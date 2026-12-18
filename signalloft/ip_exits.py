"""Latest node exits and the minimum IP evidence needed after a full report expires."""
from __future__ import annotations

import hashlib
import json
import random
import secrets
from collections import Counter

from . import ip_limits, ip_sources, network, subscriptions, util

PERIOD = 48 * 3600
SCHEMA = ip_limits.SCHEMA + """
CREATE TABLE IF NOT EXISTS ip_field_retry (
    ip TEXT NOT NULL, field TEXT NOT NULL, due INTEGER NOT NULL, failures INTEGER NOT NULL,
    PRIMARY KEY(ip,field));
CREATE TABLE IF NOT EXISTS ip_exits (
    node_key TEXT PRIMARY KEY, ip TEXT NOT NULL DEFAULT '', observed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'waiting', due INTEGER NOT NULL DEFAULT 0,
    failures INTEGER NOT NULL DEFAULT 0, queued INTEGER NOT NULL DEFAULT 0,
    revision TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ip_exit_ip ON ip_exits(ip);
CREATE TABLE IF NOT EXISTS ip_networks (ip TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ip_refresh (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), enabled INTEGER NOT NULL DEFAULT 1,
    batch INTEGER DEFAULT 5, next_start INTEGER DEFAULT 0, next_request INTEGER DEFAULT 0,
    generation INTEGER DEFAULT 0);
INSERT OR IGNORE INTO ip_refresh(singleton) VALUES (1);
CREATE TABLE IF NOT EXISTS ip_request_limits (
    provider TEXT PRIMARY KEY, until_at INTEGER NOT NULL DEFAULT 0, day INTEGER DEFAULT 0,
    used INTEGER NOT NULL DEFAULT 0, automatic INTEGER NOT NULL DEFAULT 0);
"""


def legacy_key(raw):
    data = json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def inventory(config, doc, state):
    """Map local stable identities to this process's opaque references. Never persist node config."""
    owners = state.get("usage_index", {}).get("owners", {})
    instances = state.get("ip_instances", {})
    rows = []
    for ref, raw in network.published_nodes(doc):
        old = legacy_key(raw)
        sid = owners.get(raw["name"])
        if sid:
            digest = subscriptions.connection_identity(config, sid, raw)
            key = instances.get(sid, "") + "." + digest
        else:
            key = old
        rows.append((key, ref, old, sid))
    counts = Counter(k for k, *_ in rows)
    # Distinct aliases of one connection must not overwrite one another's service tests.
    return {(k if counts[k] == 1 else k + "." + old): (ref, old, sid) for k, ref, old, sid in rows}


def read_network(db, ip):
    row = db.execute("SELECT data FROM ip_networks WHERE ip=?", (ip,)).fetchone()
    return json.loads(row[0]) if row else {"asns": [], "sources": {}}


TYPES = {"residential", "business", "commercial", "datacenter", "hosting", "mobile", "wireless",
         "education", "government"}
FIELDS = {"route", "registered", "type", "geo", "org"}


def missing(data, now):
    """Only a value for this field can refresh its clock. Do not renew it on unrelated success."""
    cutoff = now - PERIOD + 60
    sources = data["sources"]

    def recent(p, field):
        if p.get("times", {}).get(field, 0) > cutoff:
            return p.get(field)

    needed = set()
    if sources.get("ripe", {}).get("at", 0) <= cutoff:
        needed.add("route")
    if not recent(sources.get("rir", {}), "registered_code"):
        needed.add("registered")
    if not any(recent(p, "org") and (not data["asns"] or p.get("asn") in data["asns"])
               for p in sources.values()):
        needed.add("org")
    votes = Counter()
    kinds = set()
    for p in sources.values():
        code = (recent(p, "geo") or {}).get("code")
        if code:
            votes[code] += 1
        kind = (recent(p, "usage") or recent(p, "classification") or "").lower()
        if kind in TYPES:
            kinds.add("datacenter" if kind == "hosting" else kind)
    best = max(votes.values(), default=0)
    if best < 2 or best * 2 <= sum(votes.values()):
        needed.add("geo")
    if len(kinds) != 1:
        needed.add("type")
    return needed


def retries(db, ip):
    return {r["field"]: r for r in db.execute("SELECT * FROM ip_field_retry WHERE ip=?", (ip,))}


def schedule(db, ip, needed, attempted, now):
    old = retries(db, ip)
    for field in old.keys() - needed:
        db.execute("DELETE FROM ip_field_retry WHERE ip=? AND field=?", (ip, field))
    for field in needed & attempted:
        n = old[field]["failures"] if field in old else 0
        delay = (300, 1800, 7200)[min(n, 2)]
        due = now + delay + random.randint(0, delay // 10)
        db.execute("INSERT OR REPLACE INTO ip_field_retry VALUES (?,?,?,?)", (ip, field, due, n + 1))


def update_network(db, ip, providers, checked, asns=()):
    """Merge independent fields. No scores, risk signals, checks or raw responses here."""
    if not db.execute("SELECT 1 FROM ip_exits WHERE ip=?", (ip,)).fetchone():
        return
    data = read_network(db, ip)
    sources = data["sources"]
    valid = [p for p in providers if p.get("state") == "ok"]
    route = next((p for p in valid if p["id"] == "ripe" and p.get("asns")), None)
    geo = next((p for p in valid if p["id"] == "ipsb"), {})
    # Once a route has been confirmed do not replace it with a single GeoIP guess.
    origins = (route or {}).get("asns") or asns
    if not origins and not data["asns"] and geo.get("asn"):
        origins = [geo["asn"]]
    route_time = util.parse_iso((route or {}).get("checked_at"))
    routed = int(route_time.timestamp()) if route_time else checked
    if origins and routed >= data.get("routed", 0):
        if data["asns"] and list(origins) != data["asns"]:
            sources.clear()
        data.update(asns=list(origins), routed=routed)
    for p in valid:
        name = p["id"]
        if name not in (*ip_sources.NAMES, "ipsb") or name == "radar":
            continue
        ts = int(util.parse_iso(p["checked_at"]).timestamp()) if p.get("checked_at") else checked
        if ts < data.get("routed", 0) and p.get("asn") and p["asn"] not in data["asns"]:
            continue
        fields = {k: p[k] for k in ("asn", "org", "usage", "classification", "registered_code") if p.get(k)}
        for field in ("usage", "classification"):
            if fields.get(field, "").lower() not in TYPES:
                fields.pop(field, None)
        if (p.get("geo") or {}).get("code"):
            fields["geo"] = {"code": p["geo"]["code"], "city": p["geo"].get("city", "")}
        if p.get("asn") and data["asns"] and p["asn"] not in data["asns"]:
            fields = {k: v for k, v in fields.items() if k == "geo"}
        signals = {k: v for k, v in (p.get("signals") or {}).items() if k in ("hosting", "mobile")}
        if name in ("layer3", "ipfast") and not (fields.get("usage") or fields.get("classification")):
            signals = {}
        if signals and ("asn" in fields or not p.get("asn")):
            fields["signals"] = signals
        if not fields and not (name == "ripe" and route):
            continue
        row = sources.setdefault(name, {"id": name, "name": ip_sources.NAMES.get(name, "IP.SB"),
                                        "state": "ok", "times": {}})
        for key, value in fields.items():
            if ts >= row["times"].get(key, 0):
                if key == "geo" and not value["city"] and row.get(key, {}).get("code") == value["code"]:
                    value["city"] = row[key].get("city", "")
                row[key] = value
                row["times"][key] = ts
        row["at"] = max(ts, row.get("at", 0))
    db.execute("INSERT OR REPLACE INTO ip_networks VALUES (?,?)",
               (ip, json.dumps(data, ensure_ascii=False, separators=(",", ":"))))


def discard_unused(db):
    db.execute("DELETE FROM ip_field_retry WHERE NOT EXISTS (SELECT 1 FROM ip_exits e WHERE e.ip=ip_field_retry.ip)")
    db.execute("DELETE FROM ip_networks WHERE NOT EXISTS (SELECT 1 FROM ip_exits e WHERE e.ip=ip_networks.ip)")


def bind(db, key, ip, observed, due, status="ok"):
    current = db.execute("SELECT ip, observed FROM ip_exits WHERE node_key=?", (key,)).fetchone()
    if current and current["observed"] > observed:
        return False
    if current and current["ip"] and current["ip"] != ip:
        db.execute("DELETE FROM ip_node_checks WHERE node_key=?", (key,))
    db.execute("""INSERT OR REPLACE INTO ip_exits(node_key,ip,observed,status,due,revision)
                  VALUES(?,?,?,?,?,?)""", (key, ip, observed, status, due, secrets.token_hex(8)))
    if current and current["ip"] != ip:
        discard_unused(db)
    return True


def reconcile(db, nodes):
    """Adopt unambiguous v0.21 records once, then follow each publication by connection."""
    existing = {r[0] for r in db.execute("SELECT node_key FROM ip_exits")}
    for key in sorted(nodes.keys() - existing):
        _, old, _ = nodes[key]
        if key.startswith("."):
            db.execute("UPDATE OR IGNORE ip_node_checks SET node_key=? WHERE node_key=?", (key, old))
            db.execute("UPDATE ip_reports SET node_key=? WHERE node_key=?", (key, old))
        row = db.execute("""SELECT c.ip,c.observed,c.observation,r.report,r.checked
            FROM ip_node_checks c JOIN ip_reports r ON r.ip=c.ip WHERE c.node_key=?""", (key,)).fetchone()
        if not row:
            db.execute("INSERT INTO ip_exits(node_key) VALUES (?)", (key,))
            continue
        report = json.loads(row["report"])
        status = "ok" if json.loads(row["observation"]).get("binding") == "stable" else "multiple"
        bind(db, key, row["ip"], row["observed"], row["observed"] + PERIOD, status)
        update_network(db, row["ip"], report["providers"], row["checked"], report.get("asns"))
    for key in existing - nodes.keys():
        db.execute("DELETE FROM ip_exits WHERE node_key=?", (key,))
        db.execute("DELETE FROM ip_node_checks WHERE node_key=?", (key,))
        db.execute("UPDATE ip_reports SET node_key='removed' WHERE node_key=?", (key,))
    discard_unused(db)


def public(db, refs):
    exits = {}
    for row in db.execute("SELECT node_key,ip,observed,status,queued FROM ip_exits"):
        if row["node_key"] in refs:
            exits[refs[row["node_key"]]] = {k: row[k] for k in ("ip", "observed", "status", "queued")}
    for row in exits.values():
        if row["queued"] == 3:  # Confirmed, awaiting only network evidence.
            row["queued"] = 2
    ips = {row["ip"] for row in exits.values()}
    details = {}
    for ip, value in db.execute("SELECT ip,data FROM ip_networks"):
        if ip in ips:
            data = json.loads(value)
            details[ip] = {"asns": data["asns"], "providers": list(data["sources"].values())}
    return {"exits": exits, "networks": details, "auto": bool(db.execute("SELECT enabled FROM ip_refresh").fetchone()[0])}
