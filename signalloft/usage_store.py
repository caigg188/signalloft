"""Hourly, source-partitioned counters. No per-connection records."""
from __future__ import annotations

import datetime as dt
import sqlite3
import uuid
from collections import defaultdict
from contextlib import closing

from . import util
from .usage_meter import HOUR, OTHER, hourly

DEFAULTS = {"enabled": True, "sites": False, "apps": False, "helper": False}
DIMENSIONS = ("site", "app", "node", "group")
DAY = 24 * HOUR

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage_hour (
    hour INTEGER, scope TEXT, meter TEXT,
    down INTEGER, up INTEGER, observed INTEGER, first INTEGER, last INTEGER, conflicts INTEGER,
    PRIMARY KEY(hour, scope, meter)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS usage_dim (
    hour INTEGER, dim TEXT, item TEXT, route TEXT, down INTEGER, up INTEGER,
    PRIMARY KEY(dim, hour, item, route)) WITHOUT ROWID;
"""


def initialize(path):
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.executescript(SCHEMA)
        saved = dict(db.execute("SELECT key,value FROM usage_config"))
        return {k: saved.get(k, str(int(v))) == "1" for k, v in DEFAULTS.items()}


def current_labels(path, now):
    # Preserve the cardinality limit across service restarts in the same hour.
    labels = defaultdict(set)
    hour = now - now % HOUR
    with closing(sqlite3.connect(path, timeout=2)) as db:
        for dim, item in db.execute("""
                SELECT DISTINCT dim,item FROM usage_dim
                WHERE hour=? AND dim IN ('app','site') AND item NOT IN ('',?)""", (hour, OTHER)):
            labels[hour, dim].add(item)
    return labels


def update_config(path, settings, clear):
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.executemany("INSERT OR REPLACE INTO usage_config VALUES(?,?)",
                       [(k, str(int(v))) for k, v in settings.items()])
        if clear == "all":
            db.execute("DELETE FROM usage_dim")
            db.execute("DELETE FROM usage_hour")
        elif clear:
            db.execute("DELETE FROM usage_dim WHERE dim=?", (clear,))


def _label(labels, hour, dim, value):
    seen = labels[hour, dim]
    if value and value not in seen:
        if len(seen) >= (512 if dim == "site" else 192):
            return OTHER
        seen.add(value)
    return value


class Batch:
    def __init__(self):
        self.hours = {}
        self.dim = defaultdict(lambda: [0, 0])
        self.reassigned = 0
        self.token = uuid.uuid4().hex

    def add(self, start, end, parts, settings, labels, conflict=False, meter=""):
        scope = "nic" if meter else "clash"
        for first, last, split in hourly(start, end, parts):
            hour = first - first % HOUR
            record = self.hours.setdefault((hour, scope, meter), [0, 0, 0, first, last, 0])
            record[2] += last - first
            record[4] = last
            record[5] += int(conflict)
            for i, entries in enumerate(split):
                record[i] += sum(entries.values())
                if meter:
                    continue
                for (route, node, group, site, app), n in entries.items():
                    if not n:
                        continue
                    self.dim[hour, "route", "", route][i] += n
                    for d, value in (("node", node), ("group", group), ("app", app), ("site", site)):
                        if d in ("site", "app"):
                            if not settings[d + "s"]:
                                continue
                            value = _label(labels, hour, d, value)
                        self.dim[hour, d, value, route][i] += n

    def assign_apps(self, hour, transfers, labels):
        """Move previously accepted bytes within this batch, before adding the new interval."""
        debits = defaultdict(lambda: [0, 0])
        for _, route, app, down, up in transfers:
            if not app or down < 0 or up < 0:
                return False
            if down or up:
                pair = debits[hour, "app", "", route]
                pair[0] += down
                pair[1] += up
        # Validate the whole set before changing counters or consuming label slots.
        for key, (down, up) in debits.items():
            available = self.dim.get(key, (0, 0))
            if down > available[0] or up > available[1]:
                return False
        for key, (down, up) in debits.items():
            pair = self.dim[key]
            pair[0] -= down
            pair[1] -= up
            if not any(pair):
                del self.dim[key]
            self.reassigned += down + up
        for _, route, app, down, up in transfers:
            if down or up:
                pair = self.dim[hour, "app", _label(labels, hour, "app", app), route]
                pair[0] += down
                pair[1] += up
        return True

    def commit(self, path, now, prune=False):
        """Single writer. Token and deltas commit together, even if the caller retries."""
        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT value FROM usage_config WHERE key='batch'").fetchone() == (self.token,):
                return
            db.executemany("""
                INSERT INTO usage_hour VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(hour, scope, meter) DO UPDATE SET
                    down=down+excluded.down, up=up+excluded.up,
                    observed=min(3600000,observed+excluded.observed),
                    first=min(first,excluded.first), last=max(last,excluded.last),
                    conflicts=conflicts+excluded.conflicts""",
                [(*k, *v) for k, v in self.hours.items()])
            db.executemany("""
                INSERT INTO usage_dim VALUES(?,?,?,?,?,?)
                ON CONFLICT(hour, dim, item, route) DO UPDATE SET
                    down=down+excluded.down, up=up+excluded.up""",
                [(*k, *v) for k, v in self.dim.items()])
            db.execute("INSERT OR REPLACE INTO usage_config VALUES('batch',?)", (self.token,))
            if prune:
                cutoff = now - now % HOUR
                db.execute("DELETE FROM usage_hour WHERE hour < ?", (cutoff - 90 * DAY,))
                db.execute("DELETE FROM usage_dim WHERE hour < ?", (cutoff - 90 * DAY,))
                db.execute("DELETE FROM usage_dim WHERE dim IN ('app','site') AND hour < ?", (cutoff - 35 * DAY,))


def boundaries(period, now):
    local = dt.datetime.fromtimestamp(now / 1000, util.TZ)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    today = int(midnight.timestamp()) * 1000
    if period == "day":
        return today, HOUR, 24
    if period == "week":
        return today - 6 * DAY, DAY, 7
    if period == "month":
        return today - (local.day-1) * DAY, DAY, local.day
    raise ValueError("range")


def breakdown(db, start, stop, dim, route, limit, offset):
    # Rank the full period before paging, then return all routes for the selected items.
    cond = "hour>=? AND hour<? AND dim=?"
    params = [start, stop, dim]
    if route:
        cond += " AND route=?"
        params.append(route)
    data = db.execute(f"""
        WITH grouped AS (
          SELECT item,route,sum(down) AS rx,sum(up) AS tx FROM usage_dim
          WHERE {cond} GROUP BY item,route
        ), totals AS (
          SELECT item,sum(rx) AS d,sum(tx) AS u FROM grouped GROUP BY item
        ), ranked AS (
          SELECT item,d+u AS n FROM totals ORDER BY n DESC,item LIMIT ? OFFSET ?
        ), stats AS (
          SELECT count(*),coalesce(sum(d),0),coalesce(sum(u),0),
                 coalesce(sum(CASE WHEN item!='' THEN d+u END),0) FROM totals
        ), page AS (
          SELECT item,route,rx,tx,n FROM grouped JOIN ranked USING(item)
        )
        SELECT stats.*,page.item,route,rx,tx FROM stats LEFT JOIN page ON 1
        ORDER BY n DESC,item,route""", [*params, limit, offset])
    items = {}
    # The aggregate on the left always yields one stats row, even past the last page.
    for *counts, item, origin, down, up in data:
        if item is None:
            continue
        items.setdefault(item, []).append({"id": origin, "down": down, "up": up})
    return {"count": counts[0], "down": counts[1], "up": counts[2], "identified": counts[3],
            "rows": [{"name": k, "parts": v} for k, v in items.items()]}


def query(path, now, period, scope, *, by=None, route="", limit=50, offset=0):
    start, step, count = boundaries(period, now)
    stop = now - now % HOUR + HOUR
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("BEGIN")
        if by:
            return breakdown(db, start, stop, by, route, limit, offset)
        points = [{"at": start+i*step, "down": 0, "up": 0, "observed": 0} for i in range(count)]
        first = last = None
        conflicts = 0
        observed = {}
        meters = defaultdict(lambda: [0, 0])
        for hour, meter, down, up, duration, a, b, errors in db.execute("""
                SELECT hour,meter,down,up,observed,first,last,conflicts
                FROM usage_hour WHERE hour>=? AND hour<? AND scope=?""", (start, stop, scope)):
            first = min(first, a) if first is not None else a
            last = max(last, b) if last is not None else b
            conflicts += errors
            observed[hour] = max(observed.get(hour, 0), duration)
            p = points[(hour-start)//step]
            p["down"] += down
            p["up"] += up
            if meter:
                meters[meter][0] += down
                meters[meter][1] += up
        for hour, duration in observed.items():
            points[(hour-start)//step]["observed"] += duration
        ranks = {}
        if scope == "clash":
            for origin, down, up in db.execute("""
                    SELECT route,sum(down),sum(up) FROM usage_dim
                    WHERE hour>=? AND hour<? AND dim='route' GROUP BY route""", (start, stop)):
                meters[origin] = [down, up]
            ranks = {d: breakdown(db, start, stop, d, "", 10, 0) for d in DIMENSIONS}
        return {"range": period, "scope": scope, "now": now, "first": first, "last": last,
                "points": points, "step": step, "conflicts": conflicts, "ranks": ranks,
                "meters": [{"id": k, "down": v[0], "up": v[1]} for k, v in sorted(meters.items())]}
