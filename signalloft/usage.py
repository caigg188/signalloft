"""One collector per serving process. UI reads never start sampling."""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
import urllib.parse
from collections import Counter, defaultdict

from . import clash_api, network, usage_meter as meter, usage_store as history
from .app_icons import AppIcons
from .usage_attribution import Attribution
from .usage_compare import Comparison
from .config import history_db_path, mixed_port

log = logging.getLogger("signalloft.usage")


def millis():
    return time.time_ns() // 1_000_000


class SettingsChanged(Exception):
    pass


class Usage:
    def __init__(self, config, store):
        self.config, self.store = config, store
        self.path = history_db_path(config)
        self.settings = None
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.batch = history.Batch()
        self.labels = defaultdict(set)
        self.generation = 0
        self.index = ({}, set())
        self.ports = {}
        self.next_index = self.next_helper = self.next_nic = self.next_ports = 0
        self.next_flush = self.next_prune = 0
        self.write_error = False
        self.attribution = None if config.get("usage_algorithm") == "legacy" else Attribution()
        self.reassigned = 0
        self.trial = None
        self.reset()

    def reset(self):
        if self.attribution:
            self.attribution.pending.clear()
        if self.trial:
            self.trial.cut()
        self.generation += 1
        self.icons = AppIcons(self.config.get("local", {}).get("external_volume"))
        self.previous = self.live = None
        self.helpers = {}
        self.tried = set()
        self.interfaces = {}
        self.next_nic = self.next_helper = 0

    def start(self):
        try:
            self.trial = Comparison.load(self.config)
        except Exception as exc:
            log.warning("Could not load usage comparison (%s)", type(exc).__name__)
        self.thread = threading.Thread(target=self.loop, name="usage", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    def flush(self, now):
        if self.batch.hours or now >= self.next_prune:
            try:
                self.batch.commit(self.path, now, prune=now >= self.next_prune)
            except (sqlite3.Error, OSError, OverflowError):
                self.write_error = True
                raise
            if now >= self.next_prune:
                self.next_prune = now + history.DAY
            self.reassigned += self.batch.reassigned
            self.batch = history.Batch()
            self.write_error = False
            self.labels = defaultdict(set, {k: v for k, v in self.labels.items() if k[0] >= now - now % meter.HOUR})
        self.next_flush = now + 30000
        if self.attribution:
            self.attribution.pending.clear()
        if self.trial:
            self.trial.cut()

    def _end_trial(self, *, erase=False):
        trial, self.trial = self.trial, None
        if trial:
            try:
                if erase:
                    trial.cancel()
                else:
                    trial.save()
            except Exception as exc:
                log.warning("Could not save usage comparison (%s)", type(exc).__name__)

    def preferences(self):
        with self.lock:
            if self.settings is None:
                raise OSError
            return self.settings.copy()

    def change(self, action, body, *, expected=None):
        if action == "settings":
            if set(body) != set(history.DEFAULTS) or not all(type(v) is bool for v in body.values()):
                raise ValueError
            if body["helper"] and not body["apps"]:
                raise ValueError
        elif (action != "clear" or set(body) != {"dimension", "confirm"} or body["confirm"] is not True
              or body["dimension"] not in ("app", "site", "all")):
            raise ValueError
        with self.lock:
            if self.settings is None:
                raise OSError
            if expected is not None and self.settings != expected:
                raise SettingsChanged
            self.flush(millis())
            new = body if action == "settings" else self.settings
            history.update_config(self.path, new, body.get("dimension"))
            self.settings = new
            self.reassigned = 0
            if action == "clear" or not all(new.values()):
                self._end_trial(erase=True)
            if action == "clear":
                for key in list(self.labels):
                    if body["dimension"] in ("all", key[1]):
                        del self.labels[key]
            self.reset()
            return {"ok": True, "settings": new}

    def report(self, raw, rank):
        q = dict(urllib.parse.parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=8))
        if len(q) != (raw.count("&")+1 if raw else 0):
            raise ValueError
        period = q.pop("range", "week")
        scope = q.pop("scope", "clash")
        if scope not in ("clash", "nic"):
            raise ValueError
        options = {}
        if rank:
            dim = q.pop("by", "")
            limit, offset = int(q.pop("limit", "50")), int(q.pop("offset", "0"))
            route = q.pop("route", "")
            if (scope != "clash" or dim not in history.DIMENSIONS or len(route) > 128
                    or not 1 <= limit <= 100 or not 0 <= offset <= 1000000):
                raise ValueError
            options.update(by=dim, route=route, limit=limit, offset=offset)
        if q:
            raise ValueError
        with self.lock:
            if self.settings is None:
                raise OSError
            status = {"settings": self.settings, "write_error": self.write_error,
                      "clash_online": self.previous is not None, "nic_online": bool(self.interfaces)}
            if scope == "clash" and not rank:
                status["algorithm"] = "v2" if self.attribution else "legacy"
                status["reassigned_app_bytes"] = self.reassigned
        return {"ok": True, **status, **history.query(self.path, millis(), period, scope, **options)}

    def app_icons(self, raw):
        # Reuse the authenticated, paged rank query. Never accept a path, app
        # name or bundle identifier from the browser, even on localhost.
        icons = self.icons
        page = self.report("by=app" + ("&" + raw if raw else ""), True)
        settings = page["settings"]
        images = {}
        if settings["enabled"] and settings["apps"] and icons is self.icons:
            images = icons.lookup([r["name"] for r in page["rows"] if r["name"] not in ("", meter.OTHER)])
        # A concurrent clear or settings change invalidates an in-flight batch.
        return {"ok": True, "icons": images if icons is self.icons else {}}

    def connections(self):
        with self.lock:
            if self.live is not None and self.settings["enabled"]:
                if time.monotonic() - self.live.get("at", 0) <= 6:
                    return self.live
                if not self.live["connected"]:
                    return self.live
        return network.connections(self.config)

    def collect_nic(self, now):
        if now >= self.next_ports:
            self.ports = meter.physical_ports()
            self.next_ports = now + (300 if self.ports else 30)
        values = meter.interface_counters(self.ports) if self.ports else {}
        wall, mono = millis(), time.monotonic()
        return {k: meter.Frame(wall, mono, link, pair, {}) for k, (link, pair) in values.items()}

    def tick(self):
        with self.lock:
            if self.settings is None:
                saved = history.initialize(self.path)
                self.labels = history.current_labels(self.path, millis())
                self.settings = saved
            if self.trial and not all(self.settings.values()):
                self._end_trial(erase=True)
            if self.write_error or (not self.settings["enabled"] and millis() >= self.next_prune):
                self.flush(millis())
            if not self.settings["enabled"]:
                return
            epoch, settings = self.generation, self.settings
            previous, helpers, tried = self.previous, self.helpers, self.tried

        # Do not hold a lock across a controller request or a macOS process lookup.
        now = time.monotonic()
        if now >= self.next_index:
            try:
                self.index = meter.load_index(self.config, self.store)
            except (OSError, ValueError, KeyError, TypeError):
                self.index = ({}, set())
            self.next_index = now + 30
        data, identity = clash_api.request_with_session(self.config, "/connections", timeout=1.5)
        wall, mono = millis(), time.monotonic()
        live = network.connection_view(data, mono)
        inbound = mixed_port(self.config)
        current = meter.frame(data, wall, mono, identity, settings, self.index, previous, helpers,
                              inbound=inbound) if data else None
        matches = {}
        lookups = [] if self.trial else None
        lookup_ns = 0
        lookup = current and settings["helper"] and now >= self.next_helper
        if lookup:
            before = time.monotonic_ns()
            matches = meter.match_helpers(current, tried, inbound=inbound, observations=lookups)
            lookup_ns = time.monotonic_ns() - before
        interfaces = self.collect_nic(now) if now >= self.next_nic else None

        with self.lock:
            if self.generation != epoch:
                return
            self.live = live
            self.previous = current
            self.helpers = matches
            if lookup:
                # Retry unresolved sockets only as part of a lookup for new clients.
                self.tried = {(k, c.port) for k, c in current.live.items() if c.port and not c.app}
                self.next_helper = now + 5
            elif not current:
                self.tried = set()
            old_parts, old_ns, measured = None, 0, None
            if current and meter.continuous(previous, current, 6):
                before = time.thread_time_ns() if self.trial else 0
                if self.attribution:
                    result = self.attribution.measure(previous, current, audit=bool(self.trial))
                    if self.trial:
                        measured = result, time.thread_time_ns() - before, self.attribution.pending
                    parts, conflict = result.parts, result.conflict
                    if result.transfers and settings["apps"] and settings["helper"]:
                        hour = wall - wall % meter.HOUR
                        if not self.batch.assign_apps(hour, result.transfers, self.labels):
                            log.warning("Discarded unmatched app transfers in current usage batch")
                else:
                    old_parts, conflict = meter.changes(previous, current)
                    if self.trial:
                        old_ns = time.thread_time_ns() - before
                    parts = old_parts
                self.batch.add(previous.wall, wall, parts, settings, self.labels, conflict)
            elif self.attribution:
                self.attribution.pending.clear()
            if self.trial:
                try:
                    if not self.trial.observe(wall, previous, current, data, self.index,
                                              old_parts, old_ns, lookups, lookup_ns, measured=measured):
                        self.trial = None
                except Exception as exc:
                    # Diagnostic failure must never invalidate the real frame or its batch.
                    log.warning("Stopped usage comparison (%s)", type(exc).__name__)
                    self.trial.data["status"] = "failed"
                    self._end_trial()
            if interfaces is not None:
                for name, cur in interfaces.items():
                    old = self.interfaces.get(name)
                    if meter.continuous(old, cur, 45):
                        delta = [Counter({"": n-o}) for n, o in zip(cur.totals, old.totals)]
                        self.batch.add(old.wall, cur.wall, delta, settings, self.labels, meter=name)
                self.interfaces = interfaces
                self.next_nic = now + 15
            if (wall >= self.next_flush or wall < self.next_flush - 30000
                    or (previous and wall // meter.HOUR != previous.wall // meter.HOUR)):
                self.flush(wall)

    def loop(self):
        failures = 0
        while not self.stop_event.is_set():
            start = time.monotonic()
            try:
                self.tick()
                bad = self.settings["enabled"] and self.previous is None
                failures = min(4, failures+1) if bad else 0
            except Exception as exc:
                if not failures:
                    log.warning("Usage paused (%s)", type(exc).__name__)
                failures = min(4, failures+1)
                with self.lock:
                    self.reset()
            interval = min(30, 2 * 2**failures)
            self.stop_event.wait(max(.1, interval - (time.monotonic()-start)))
        with self.lock:
            if self.settings is not None:
                try:
                    self.flush(millis())
                except (OSError, sqlite3.Error, OverflowError):
                    log.warning("Could not persist last usage batch")
            self._end_trial()
