"""Reconcile a continuous pair of Clash snapshots and track unlabelled app bytes."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from . import usage_meter as meter


@dataclass
class Interval:
    parts: list
    # Per direction, before reconciliation. Inner observations are separate.
    observed: list
    inner: list
    conflict: bool
    # Only eligible for transfer from the unlabelled app bucket of the SAME open batch.
    transfers: list
    # In-memory detail for checking both methods against the same observations.
    rows: dict


class Attribution:
    def __init__(self):
        self.pending = {}

    def measure(self, prev, cur, *, audit=False):
        """Requires consecutive frames. Never allocate an unobserved byte to an app or site."""
        parts = [Counter(), Counter()]
        inner = [0, 0]
        rows = {}
        transfers = []
        pending = {}
        same_hour = prev.wall // meter.HOUR == cur.wall // meter.HOUR
        if not same_hour:
            self.pending.clear()

        for key, c in cur.live.items():
            old = prev.live.get(key)
            if not old and not meter.new_since(key[1], prev, cur):
                continue
            rx, tx = c.totals
            if old:
                rx -= old.totals[0]
                tx -= old.totals[1]
            # frame() retains a port only for a unique, eligible local socket.
            valid = (same_hour and not c.inner and c.port and rx >= 0 and tx >= 0
                     and c.port.isascii() and 0 < int(c.port) <= 65535)
            if valid and old and c.port == old.port and c.route == old.route and key in self.pending:
                for at, down, up in self.pending[key]:
                    if cur.mono - at > 8:
                        continue
                    if c.app:
                        transfers.append((key, c.route, c.app, down, up))
                    else:
                        pending.setdefault(key, []).append((at, down, up))
            if rx <= 0 and tx <= 0:
                continue
            delta = max(0, rx), max(0, tx)
            if audit:
                rows[key] = (delta, c.inner)
            if c.inner:
                # Some internal trackers never advance the global counters. Others may:
                # any corresponding budget remains unattributed, never deducted from totals.
                inner[0] += delta[0]
                inner[1] += delta[1]
                continue
            tags = c.route, c.node, c.group, c.site, c.app
            for i, n in enumerate(delta):
                if n:
                    parts[i][tags] += n
            if valid and not c.app:
                pending.setdefault(key, []).append((cur.mono, *delta))

        observed = [p.total() for p in parts]
        conflict = False
        for i, part in enumerate(parts):
            budget = cur.totals[i] - prev.totals[i]
            if observed[i] > budget:
                conflict = True
                part.clear()
                # Never give a label to an observation discarded because of a conflict.
                for entries in pending.values():
                    at, down, up = entries[-1]
                    if at == cur.mono:
                        entries[-1] = (at, 0 if i == 0 else down, 0 if i == 1 else up)
            if budget > part.total():
                part[meter.UNKNOWN, "", "", "", ""] += budget - part.total()
        self.pending = pending
        return Interval(parts, observed, inner, conflict, transfers, rows)
