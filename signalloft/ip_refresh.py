"""Paced and one-shot exit checks for the current publication. No service tests or report writes."""
from __future__ import annotations

import http.client
import logging
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing

import yaml

from . import clash_api, ip_exits, ip_limits, ip_probe, ip_sources, network, verge
from .config import mixed_port
from .ip_exits import PERIOD
from .ip_limits import reserve

log = logging.getLogger("signalloft.ip_refresh")
BACKOFF = (300, 1800, 7200)


class Cancelled(Exception):
    pass


def next_slot(keys, key, now):
    # Stable slots, rather than perpetuating an import-time burst every two days.
    if len(keys) == 1:
        return now + PERIOD
    phase = sorted(keys).index(key) * PERIOD // len(keys)
    return now + (phase - now - 60) % PERIOD + 60


def settings(db):
    row = db.execute("SELECT enabled,batch FROM ip_refresh").fetchone()
    return {"auto": bool(row[0]), "batch": row[1]}


class Refresh:
    def __init__(self, quality, refresher):
        self.quality = quality
        self.history = quality.history
        self.config = quality.config
        self.refresher = refresher
        self.stop = threading.Event()
        self.worker = None
        self.batch = []
        # Serialize evidence for one IP, without retaining an unbounded map of IPs.
        self.ip_locks = [threading.Lock() for _ in range(128)]

    def options(self, body=None):
        with self.history.lock:
            inventory = self.history.sync() if body and ("queue" in body or "fast" in body) else {}
            with closing(self.history._connect()) as db, db:
                if body is None:
                    return settings(db)
                db.execute("BEGIN IMMEDIATE")
                if set(body) == {"cancel"} and body["cancel"] is True:
                    db.execute("UPDATE ip_refresh SET generation=generation+1")
                    n = db.execute("UPDATE ip_exits SET queued=0 WHERE queued").rowcount
                    result = {"cancelled": n}
                elif set(body) in ({"queue"}, {"fast"}):
                    fast = "fast" in body
                    refs = body["fast" if fast else "queue"]
                    if (not isinstance(refs, list) or len(refs) > 3
                            or any(not isinstance(ref, str) for ref in refs)):
                        raise ValueError
                    sources = self.history.store.state.get("sources", {})
                    targets = [k for k, (ref, _, sid) in inventory.items() if sid and (not refs or ref in refs)
                               and not sources.get(sid, {}).get("stale")]
                    if not targets or (refs and len(targets) != len(refs)):
                        raise ValueError
                    if db.execute("SELECT 1 FROM ip_exits WHERE queued>=2").fetchone():
                        return None
                    if fast:
                        db.execute("UPDATE ip_refresh SET generation=generation+1")
                    db.executemany("UPDATE ip_exits SET queued=? WHERE node_key=?",
                                   [(2 if fast else 1, k) for k in targets])
                    result = {"queued": len(targets)}
                else:
                    if set(body) != {"expected", "settings"}:
                        raise ValueError
                    for opt in body.values():
                        if (not isinstance(opt, dict) or set(opt) != {"auto", "batch"}
                                or type(opt["auto"]) is not bool or type(opt["batch"]) is not int
                                or opt["batch"] not in (5, 10)):
                            raise ValueError
                    if body["expected"] != settings(db):
                        return None
                    result = body["settings"]
                    db.execute("UPDATE ip_refresh SET enabled=?,batch=?,generation=generation+1",
                               (result["auto"], result["batch"]))
                    if not result["auto"]:
                        db.execute("UPDATE ip_exits SET queued=0")
            self.batch.clear()
            self.history.changed()
        if "fast" in body:
            self.tick()
        return result

    def tick(self):
        if self.stop.is_set() or self.refresher.running or self.quality.busy.locked():
            return
        with self.history.lock:
            if self.worker and self.worker.is_alive():
                return
            nodes = self.history.sync()
            if not nodes:
                return
            now = int(time.time())
            with closing(self.history._connect()) as db, db:
                config = db.execute("SELECT * FROM ip_refresh").fetchone()
                state = self.history.store.state
                eligible = {k for k, (_, _, sid) in nodes.items() if sid
                            and not state.get("sources", {}).get(sid, {}).get("stale")}
                fast = [dict(r) for r in db.execute("SELECT * FROM ip_exits WHERE queued>=2 ORDER BY queued DESC")]
                if fast:
                    jobs = [(dict(r, publication=self.history.version), nodes[r["node_key"]][0],
                             config["generation"]) for r in fast
                            if r["node_key"] in eligible]
                    stale = [(r["node_key"],) for r in fast if r["node_key"] not in eligible]
                    if stale:
                        db.executemany("UPDATE ip_exits SET queued=0 WHERE node_key=?", stale)
                        self.history.changed()
                    if jobs:
                        self.worker = threading.Thread(target=self._fast, args=(jobs,), daemon=True, name="exit-fast")
                        self.worker.start()
                    return
                if config["next_start"] > now:
                    return
                if not self.batch:
                    rows = db.execute("""SELECT node_key FROM ip_exits
                        WHERE queued OR (? AND due<=?)
                        ORDER BY queued DESC,due,observed,substr(node_key,instr(node_key,'.')+1)""", (config["enabled"], now))
                    for row in rows:
                        if row[0] in eligible:
                            self.batch.append(row[0])
                            if len(self.batch) == config["batch"]:
                                break
                while self.batch:
                    key = self.batch.pop(0)
                    if key not in eligible:
                        continue
                    row = db.execute("""SELECT * FROM ip_exits WHERE node_key=?
                        AND (queued OR (? AND due<=?))""", (key, config["enabled"], now)).fetchone()
                    if row:
                        break
                else:
                    if not config["enabled"]:
                        return
                    due = db.execute("""SELECT e.* FROM ip_exits e JOIN ip_field_retry f ON f.ip=e.ip
                                        WHERE e.status='ok' AND f.due<=? ORDER BY f.due""", (now,))
                    row = next((r for r in due if r["node_key"] in eligible), None)
                    if not row:
                        return
                    key = row["node_key"]
                    row = dict(row, repair=True)
                db.execute("UPDATE ip_refresh SET next_start=?", (now + 30,))
            job = dict(row, publication=self.history.version)
            self.worker = threading.Thread(target=self._run, args=(job, nodes[key][0], config["generation"]),
                                           daemon=True, name="exit-refresh")
            self.worker.start()

    def _fast(self, jobs):
        # Limit isolated kernels independently of the provider budgets.
        with ThreadPoolExecutor(max_workers=6, thread_name_prefix="exit") as pool:
            active = set()
            for token in jobs:
                if len(active) >= 6:
                    done, active = wait(active, return_when=FIRST_COMPLETED)
                    self._check_workers(done)
                if self.stop.is_set() or self.refresher.running or self.quality.busy.locked():
                    break
                with self.history.lock, closing(self.history._connect()) as db:
                    if db.execute("SELECT generation FROM ip_refresh").fetchone()[0] != token[2]:
                        break
                active.add(pool.submit(self._run, *token))
                if self.stop.wait(0.7):
                    break
            self._check_workers(active)

    @staticmethod
    def _check_workers(done):
        for task in done:
            if task.exception():
                # A transport exception may contain a URL or node configuration.
                log.warning("Unexpected exit worker failure (%s)", type(task.exception()).__name__)

    def _current(self, db, job, ref, generation):
        # Caller holds the publication lock, but never during network I/O or waits.
        key = job["node_key"]
        if self.stop.is_set() or self.refresher.running or self.quality.busy.locked():
            raise Cancelled
        state = self.history.store.state
        mapping = self.history.nodes.get(key)
        if (not mapping or mapping[0] != ref or job["publication"] != self.history.version
                or self.history.version != (state.get("profile_hash"), state.get("ip_instances", {}))
                or state.get("sources", {}).get(mapping[2], {}).get("stale")):
            raise Cancelled
        current = db.execute("""SELECT r.next_request FROM ip_refresh r, ip_exits e WHERE
            e.node_key=? AND e.revision=? AND r.generation=?""",
                             (key, job["revision"], generation)).fetchone()
        if not current:
            raise Cancelled
        return current[0]

    def _pace(self, token):
        while True:
            with self.history.lock, closing(self.history._connect()) as db, db:
                delay = self._current(db, *token) - time.time()
                if token[0]["queued"] >= 2:
                    return
                if delay <= 0:
                    db.execute("UPDATE ip_refresh SET next_request=?", (time.time() + 5,))
                    return
            if self.stop.wait(min(5, delay)):
                raise Cancelled

    def _run(self, job, ref, generation):
        token = (job, ref, generation)
        try:
            job["started"] = time.monotonic()
            self._check(token)
            if not job.get("repair") and job["queued"] != 3 and not self._measure(token):
                return
            with self.ip_locks[hash(job["ip"]) % len(self.ip_locks)]:
                self._enrich(token)
        except Cancelled:
            return
        except (ip_probe.ProbeError, ip_sources.Unavailable, http.client.HTTPException,
                subprocess.SubprocessError, OSError, ValueError, RuntimeError, yaml.YAMLError):
            if job.get("repair") or job.get("confirmed") or job["queued"] == 3:
                log.warning("Exit evidence deferred")
                return
            try:
                self._failed(token, "failed")
            except Cancelled:
                pass
        except sqlite3.Error:
            log.warning("Exit storage unavailable")

    def _failed(self, token, status, retry=0, reason="probe_error"):
        job = token[0]
        wait = max(retry, BACKOFF[min(job["failures"], len(BACKOFF) - 1)])
        with self.history.lock, closing(self.history._connect()) as db, db:
            self._current(db, *token)
            db.execute("""UPDATE ip_exits SET status=?,failures=failures+1,due=?,queued=0
                          WHERE node_key=?""", (status, int(time.time()) + wait, job["node_key"]))
        self.history.changed()
        ip_limits.record(self.history, "exit", {"state": status, "reason": reason, "retry_after": wait},
                         self._batch_id(token), job["started"])

    def _check(self, token):
        with self.history.lock, closing(self.history._connect()) as db:
            self._current(db, *token)

    def _reserve(self, token, name):
        def pause(delay):
            if self.stop.wait(delay):
                raise Cancelled
            self._check(token)

        self._pace(token)
        return reserve(self.history, name, False, True, pause=pause)

    @staticmethod
    def _batch_id(token):
        return ("fast-" if token[0]["queued"] >= 2 else "auto-") + str(token[2])

    def _measure(self, token):
        job, ref, _ = token
        key = job["node_key"]
        cfg = self.config
        doc, digest = network._read_profile(cfg)
        if not digest or digest != self.history.version[0]:
            raise ip_probe.ProbeError("当前订阅已变更")
        if not verge.runtime_marker(g["name"] for g in doc.get("proxy-groups", [])):
            # Older, unmarked profiles can only be matched structurally.
            served = self.history.store.state.get("clash", {}).get("last_served_hash")
            runtime = (clash_api.request(cfg, "/proxies", timeout=2) or {}).get("proxies")
            if served != digest or not verge.runtime_evidence(doc, runtime):
                raise ip_probe.ProbeError("未确认当前订阅结构")
        raw = ip_probe.resolve(cfg, ref)
        with ip_probe._isolated(cfg, raw) as (port, auth):
            wait = self._reserve(token, "ipsb")
            if wait:
                return self._failed(token, "limited", wait, "source_paused")
            started = time.monotonic()
            try:
                ip, geo = ip_sources.exit_info(port, auth)
            except (ip_sources.Unavailable, ValueError, OSError, http.client.HTTPException) as exc:
                failure = exc.result() if isinstance(exc, ip_sources.Unavailable) else {"state": "failed"}
                self._record_echo(token, "ipsb_exit", failure, started)
                if failure["state"] in ("limited", "denied") or failure.get("retry_after"):
                    return self._failed(token, "limited", failure.get("retry_after", 0), "source_paused")
                wait = self._reserve(token, "ipsb")
                if wait:
                    return self._failed(token, "limited", wait, "source_paused")
                ip = self._echo(token, ip_probe.ECHOES[1], port, auth)
                if not ip:
                    return self._failed(token, "failed", reason="no_ipv4")
                geo = {}
            else:
                self._record_echo(token, "ipsb_exit", {"state": "ok"}, started)
            now = int(time.time())
            if not geo or ip != job["ip"] or now - job["observed"] > PERIOD * 2 or job["status"] != "ok":
                self._pace(token)
                other = self._echo(token, ip_probe.ECHOES[0], port, auth)
                if other != ip:
                    return self._failed(token, "multiple" if other else "failed",
                                        reason="different_ipv4" if other else "no_second_ipv4")
        ip_probe.resolve(cfg, ref)
        with self.history.lock, closing(self.history._connect()) as db, db:
            self._current(db, *token)
            due = next_slot(self.history.nodes, key, now)
            old = ip_exits.read_network(db, ip)
            if not ip_exits.bind(db, key, ip, now, due):
                raise Cancelled
            if job["queued"] == 2:
                job["queued"] = 3
                db.execute("UPDATE ip_exits SET queued=3 WHERE node_key=?", (key,))
            job["ip"], job["geo"], job["confirmed"] = ip, geo, True
            job["changed"] = bool(geo.get("asn") and old["asns"] and geo["asn"] not in old["asns"])
            ip_exits.update_network(db, ip, [geo], now)
            job["revision"] = db.execute("SELECT revision FROM ip_exits WHERE node_key=?", (key,)).fetchone()[0]
            # Interrupted ordinary checks can also finish without running another kernel.
            db.execute("INSERT OR IGNORE INTO ip_field_retry VALUES (?,?,?,0)", (ip, "pending", now + 300))
        self.history.changed()
        ip_limits.record(self.history, "exit", {"state": "ok"}, self._batch_id(token), job["started"])
        return True

    def _record_echo(self, token, name, row, started):
        # A dead node is not an outage of the management connection.
        ip_limits.record(self.history, name, row, self._batch_id(token), started)
        if name.startswith("ipsb") and (row["state"] in ("limited", "denied") or row.get("retry_after")):
            ip_limits.cooldown(self.history, "ipsb", row.get("retry_after") or 300)

    def _echo(self, token, target, port, auth):
        start = time.monotonic()
        row = ip_probe._echo(target, port, auth)
        name = "ipify" if target == ip_probe.ECHOES[0] else "ipsb_ip"
        self._record_echo(token, name, {"state": "ok" if row.get("ip") else "failed", **row}, start)
        return row.get("ip")

    def _lookup(self, token, name):
        job, ip = token[0], token[0]["ip"]
        with self.quality.gates.slots[name]:
            if self._reserve(token, name):
                return
            started = time.monotonic()
            result = ip_sources.lookup(name, ip, "", port=mixed_port(self.config))
            ip_limits.record(self.history, name, result, self._batch_id(token), started)
        if result["state"] != "ok":
            return
        with self.history.lock, closing(self.history._connect()) as db, db:
            self._current(db, *token)
            rows = [{"id": name, **result}]
            if name == "ripe" and job.get("geo"):
                rows.append(job["geo"])
            ip_exits.update_network(db, ip, rows, int(time.time()))
        self.history.changed()

    def _enrich(self, token):
        job, ip = token[0], token[0]["ip"]
        now = int(time.time())
        with self.history.lock, closing(self.history._connect()) as db:
            self._current(db, *token)
            data = ip_exits.read_network(db, ip)
            due = ip_exits.retries(db, ip)
        pending = ip_exits.missing(data, now)
        if job.get("changed"):
            pending.add("route")
        pending -= {k for k, r in due.items() if r["due"] > now}
        if job.get("repair") and "pending" not in due:
            pending &= due.keys()
        attempted = pending.copy()
        # Use only confirmed IPs and the management connection for third-party lookups.
        for name, fields in (("ripe", {"route"}), ("rir", {"registered"}), ("ipsb", {"org"}),
                             ("layer3", {"type"}), ("ipfast", {"type"}), ("ip2location", {"geo", "org"})):
            if not pending & fields:
                continue
            if name == "ipsb" and job.get("geo"):
                continue
            self._lookup(token, name)
            with self.history.lock, closing(self.history._connect()) as db:
                self._current(db, *token)
                fresh = ip_exits.read_network(db, ip)
            if name == "ripe" and fresh["asns"] != data["asns"]:
                attempted = ip_exits.FIELDS.copy()
            pending = ip_exits.missing(fresh, int(time.time())) & attempted
        with self.history.lock, closing(self.history._connect()) as db, db:
            self._current(db, *token)
            now = int(time.time())
            needed = ip_exits.missing(ip_exits.read_network(db, ip), now)
            ip_exits.schedule(db, ip, needed, attempted, now)
            if job["queued"] == 3:
                db.execute("UPDATE ip_exits SET queued=0 WHERE node_key=?", (job["node_key"],))
        self.history.changed()
