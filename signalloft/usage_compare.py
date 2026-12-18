"""Opt-in, fixed 24-hour comparison. No label or endpoint is serialized."""
from __future__ import annotations

import json
import os
import resource
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from . import local, usage_meter as meter
from .usage_attribution import Attribution

DAY = 24 * meter.HOUR


def _parts_size(parts):
    return sum(sys.getsizeof(p) + sum(sys.getsizeof(k) for k in p) for p in parts)


def _totals(part, budget, seen):
    if part.total() != budget:
        raise ValueError("direction totals do not reconcile")
    conflict = seen > budget
    counts = Counter(total=budget, unknown=0, app=0, site=0, retro=0, over=max(0, seen - budget), conflicts=int(conflict),
                     conflict=budget if conflict else 0, gap=max(0, budget - seen))
    for (route, _, _, site, app), n in part.items():
        if route == meter.UNKNOWN:
            counts["unknown"] += n
        if site:
            counts["site"] += n
        if app:
            counts["app"] += n
    counts["unresolved"] = counts["unknown"] - counts["conflict"] - counts["gap"]
    counts["site_unobserved"] = counts["conflict"] + counts["gap"]
    return counts


def _percent(n, total):
    return round(100 * n / total, 4) if total else None


def summary(doc):
    """Weight by bytes across hours. Unchecked labels are not evidence of a match."""
    out = {"coverage_pct": _percent(doc["observed_ms"], doc["last"] - doc["start"])}
    checks = Counter()
    for bucket in doc["hours"].values():
        checks.update(bucket["checks"])
    for method in ("old", "new"):
        values = Counter()
        for bucket in doc["hours"].values():
            for direction in ("down", "up"):
                row = bucket[method + "_" + direction]
                if row["total"] != bucket["old_" + direction]["total"]:
                    raise ValueError("different comparison budgets")
                values.update(row)
        total = values["total"]
        stats = dict(values)
        stats.update(unknown_pct=_percent(values["unknown"], total),
                     site_pct=_percent(values["site"], total), app_pct=_percent(values["app"], total))
        for kind in ("route", "site", "app", "retro"):
            assigned = total - values["unknown"] if kind == "route" else values[kind]
            field = ("retro_app" if kind == "retro" else method + "_" + kind)
            if method == "old" and kind == "retro":
                continue
            checked, different = checks[field + "_checked"], checks[field + "_disagree"]
            if not 0 <= different <= checked <= assigned <= total:
                raise ValueError("invalid comparison checks")
            stats[kind + "_check"] = dict(checked=checked, disagree=different,
                                         unchecked=assigned-checked, disagree_pct=_percent(different, checked))
        out[method] = stats
    return out


class Checks:
    """Retain labelled amounts only until another independent socket lookup or a batch cut."""

    def __init__(self):
        self.waiting = {}
        self.verify = {}

    def add(self, prev, cur, raw, index, result, values, names):
        quality = Counter()
        ports = Counter(c.port for c in cur.live.values() if c.port)
        for key, (port, label, observed, amounts) in self.verify.items():
            c = cur.live.get(key)
            if (c and c.port == port and ports[port] == 1
                    and all(x >= y for x, y in zip(c.totals, prev.live[key].totals))):
                for kind, amount in zip(("old", "new", "retro"), amounts):
                    quality[kind + "_app_checked"] += amount
                    if label != observed:
                        quality[kind + "_app_disagree"] += amount
        self.verify.clear()

        extra = Counter()
        for key, _, _, down, up in result.transfers:
            extra[key] += down + up
        labelled = {}
        for key, (delta, internal) in result.rows.items():
            c, entry = cur.live[key], raw[key]
            meta = entry.get("metadata") or {}
            # Only recheck labels already present in a prior frame.
            prior = prev.live.get(key)
            fresh_route = meter.resolve(entry.get("chains"), index)[0] if prior else meter.UNKNOWN
            fresh_site = ""
            if prior and prior.site:
                fresh_site = meter.website(meta.get("host")) or meter.website(meta.get("sniffHost"))
            gap = meter.site_gap(meta) if not c.site else ""
            amounts = []
            for kind in ("old", "new"):
                used = 0
                for i, n in enumerate(delta):
                    stats = values[kind][i]
                    if not n or (internal and kind == "new") or stats["conflicts"]:
                        continue
                    used += n
                    if gap:
                        stats[gap] += n
                amounts.append(used)
                # Stability checks, not ground truth about the destination.
                for dim, cached, latest, missing in (("route", c.route, fresh_route, meter.UNKNOWN),
                                                    ("site", c.site, fresh_site, "")):
                    if cached != missing and latest != missing:
                        quality[f"{kind}_{dim}_checked"] += used
                        if cached != latest:
                            quality[f"{kind}_{dim}_disagree"] += used
            if c.app:
                labelled[key] = amounts

        waiting = {}
        for key in self.waiting.keys() | labelled.keys() | extra.keys():
            c = cur.live.get(key)
            if not c or not c.port or not c.app or ports[c.port] != 1:
                continue
            if meter.native_app(raw[key].get("metadata") or {}):
                continue  # bundle names and executable names need not match
            port, label, amounts = self.waiting.get(key, ("", "", (0, 0, 0)))
            if (port, label) != (c.port, c.app):
                amounts = (0, 0, 0)
            before, after = labelled.get(key, (0, 0))
            amounts = amounts[0]+before, amounts[1]+after+extra[key], amounts[2]+extra[key]
            if names.get(c.port):
                # Both ends of this second lsof must still refer to the same socket.
                self.verify[key] = c.port, c.app, names[c.port], amounts
            else:
                waiting[key] = c.port, c.app, amounts
        self.waiting = waiting
        return quality


class Comparison:
    """Single writer in Usage.tick. A saved checkpoint is a replacement, never a delta."""

    def __init__(self, path, data):
        self.path = path
        self.directory = path.parent.stat()
        self.data = data
        self.marker = None
        self.candidate = Attribution()
        self.checks = Checks()
        self.next_save = 0
        self.last_cpu = None

    @classmethod
    def load(cls, config):
        root = Path(config["paths"]["state_dir"]).expanduser()
        marker = root / "usage-comparison.json"
        if not marker.is_file():
            return None
        mount = local.checked_volume(config["local"]["external_volume"], 2 * 1024**2)
        if marker.is_symlink():
            raise ValueError("invalid comparison marker")
        directory = Path(json.loads(marker.read_text())["directory"])
        st = directory.stat()
        if (directory.resolve(strict=True) != directory or not directory.is_relative_to(mount)
                or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_dev != mount.stat().st_dev):
            raise ValueError("invalid comparison directory")
        path = directory / "comparison.json"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024**2:
            raise ValueError("invalid comparison file")
        data = json.loads(path.read_text())
        if data["status"] not in ("armed", "running"):
            return None
        if data["status"] == "running" and data["end"] != data["start"] + DAY:
            raise ValueError("invalid comparison window")
        trial = cls(path, data)
        trial.marker = marker
        return trial

    def save(self):
        if not os.path.samestat(self.directory, self.path.parent.stat()):
            raise OSError("comparison volume changed")
        if self.data["status"] in ("running", "complete"):
            self.data["summary"] = summary(self.data)
        payload = json.dumps(self.data, separators=(",", ":"), allow_nan=False).encode()
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
                os.replace(tmp, self.path)
            finally:
                tmp.unlink(missing_ok=True)
        self.data["saved_bytes"] = self.data.get("saved_bytes", 0) + len(payload)

    def cut(self):
        self.candidate.pending.clear()
        self.checks = Checks()

    def cancel(self):
        self.cut()
        self.data = {"status": "cancelled"}
        try:
            self.save()
        finally:
            # Do not re-arm a cancelled comparison after a volume outage.
            if self.marker and self.marker.is_file():
                if json.loads(self.marker.read_text()).get("directory") == str(self.path.parent):
                    self.marker.unlink()

    def observe(self, wall, prev, cur, data, index, old, old_ns, lookups, lookup_ns, *, measured=None):
        doc = self.data
        if doc["status"] == "armed":
            if not 0 <= wall - doc["armed"] <= 15 * 60_000:
                doc["status"] = "expired"
                self.save()
                return False
            if not cur:
                return True
            doc.update(status="running", start=wall, end=wall + DAY, last=wall, hours={},
                       samples=0, intervals=0, observed_ms=0, resets=0, costs={})
        if wall < doc["last"]:
            doc["status"] = "clock_reset"
            self.save()
            return False
        if wall > doc["end"]:
            doc["status"] = "complete"
            self.save()
            return False

        doc["samples"] += 1
        doc["last"] = wall
        costs = doc["costs"]
        cpu = time.thread_time_ns()
        if self.last_cpu is not None:
            costs["collector_ns"] = costs.get("collector_ns", 0) + cpu - self.last_cpu
        self.last_cpu = cpu
        if lookups:
            costs["lookups"] = costs.get("lookups", 0) + 1
            costs["lookup_wall_ns"] = costs.get("lookup_wall_ns", 0) + lookup_ns
        if (old is None and measured is None) or prev.wall < doc["start"]:
            self.cut()
            doc["resets"] += 1
        else:
            self.compare(prev, cur, data, index, old, old_ns, lookups[0] if lookups else {}, measured)
            doc["intervals"] += 1
            doc["observed_ms"] += cur.wall - prev.wall
        if wall == doc["end"]:
            doc["status"] = "complete"
        if wall >= self.next_save or doc["status"] == "complete":
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            costs["process_peak_rss"] = max(costs.get("process_peak_rss", 0), peak if sys.platform == "darwin" else peak*1024)
            self.save()
            self.next_save = wall + (30_000 if not self.next_save else 300_000)
        return doc["status"] == "running"

    def compare(self, prev, cur, data, index, old, old_ns, names, measured):
        # Run only the other algorithm here. A failure must not affect the writer.
        start = time.thread_time_ns()
        if measured is None:
            result = self.candidate.measure(prev, cur, audit=True)
            new_ns = time.thread_time_ns() - start
            pending = self.candidate.pending
        else:
            old, _ = meter.changes(prev, cur)
            old_ns = time.thread_time_ns() - start
            result, new_ns, pending = measured
        start = time.thread_time_ns()
        raw = {(r["id"], r["start"]): r for r in data.get("connections") or []
               if isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("start"), str)}
        values = {"old": [], "new": []}
        for i, seen in enumerate(result.observed):
            budget = cur.totals[i] - prev.totals[i]
            values["old"].append(_totals(old[i], budget, seen + result.inner[i]))
            values["new"].append(_totals(result.parts[i], budget, seen))
            values["new"][i]["inner_seen"] = result.inner[i]
        for _, _, _, down, up in result.transfers:
            for i, n in enumerate((down, up)):
                values["new"][i]["app"] += n
                values["new"][i]["retro"] += n

        quality = self.checks.add(prev, cur, raw, index, result, values, names)
        # Assign the same whole interval to both comparisons. The official tables still
        # split at exact hour boundaries. Transfers never cross an hour or a batch.
        hour = str((cur.wall-1) // meter.HOUR * meter.HOUR)
        bucket = self.data["hours"].setdefault(hour, {})
        updates = {"checks": quality}
        for method, pair in values.items():
            for name, row in zip(("down", "up"), pair):
                if row["unresolved"] < 0 or sum(row[k] for k in (
                        "site", "site_unobserved", "site_no_host", "site_ip", "site_invalid")) != row["total"]:
                    raise ValueError("unbalanced comparison")
                updates[method + "_" + name] = row
        for key, row in updates.items():
            total = Counter(bucket.get(key, {}))
            total.update(row)
            if key != "checks" and total["app"] > total["total"]:
                raise ValueError("application transfer overflow")
            updates[key] = total
        bucket.update(updates)
        costs = self.data["costs"]
        extra = (sys.getsizeof(pending) + sum(sys.getsizeof(items) + sum(map(sys.getsizeof, items))
                                             for items in pending.values()))
        # Container sizes at the same point in each frame. Shared strings, metadata,
        # integer contents and the separate audit verifier are excluded.
        old_size = _parts_size(old)
        new_size = (_parts_size(result.parts) + extra + sys.getsizeof(result.transfers)
                    + sum(map(sys.getsizeof, result.transfers)))
        for field, count in (("old_buffers_peak", old_size), ("new_buffers_peak", new_size),
                             ("pending_peak", extra), ("pending_clients_peak", len(pending))):
            costs[field] = max(costs.get(field, 0), count)
        for field, n in (("old_ns", old_ns), ("new_ns", new_ns),
                         ("audit_ns", time.thread_time_ns() - start)):
            costs[field] = costs.get(field, 0) + n
