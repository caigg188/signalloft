"""User-triggered IP reports and short-lived exit observations."""
from __future__ import annotations

import contextlib
import re
import secrets
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import ip_history, ip_keys, ip_limits, ip_probe, ip_services, ip_sources, network, util
from .config import mixed_port

TTL = 600
SNAPSHOT_TTL = 24 * 3600
MAX_SNAPSHOTS = 128
IP_SOURCES = tuple(k for k in ip_sources.NAMES if k != "radar")


class QualityError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _origins(rows):
    # BGP origins are authoritative for routing. Never send a guessed ASN for MOAS.
    if rows["ripe"]["state"] == "ok":
        return rows["ripe"]["asns"]
    votes = [r["asn"] for r in rows.values() if r.get("asn")]
    return sorted(set(votes)) if len(votes) >= 2 and len(set(votes)) == 1 else []


def _put(cache, key, value, ttl, capacity=64):
    cache.pop(key, None)
    if len(cache) >= capacity:
        cache.pop(next(iter(cache)))
    cache[key] = (time.monotonic() + ttl, value)


def _get(cache, key):
    expiry, value = cache.get(key, (0, None))
    if expiry > time.monotonic():
        return value
    cache.pop(key, None)


class ManualLookup:
    def __init__(self, config, store=None):
        self.config = config
        self.root = Path(config["paths"]["state_dir"])
        self.busy = threading.Lock()
        self.gates = ip_limits.Gates()
        self.observations = {}
        self.reports = {}
        self.radar = {}
        self.resume = {}
        self.revisions = {}
        self.key_store = ip_keys.Store(self.root)
        # Read-only snapshots are separate from permission to retry sources or reuse intelligence.
        self.history = ip_history.History(config, store)
        self.snapshots = {}
        self.snapshot_lock = threading.Lock()

    @contextlib.contextmanager
    def _exclusive(self):
        if not self.busy.acquire(False):
            raise QualityError(409, "已有 IP 检测在进行，请稍后再试")
        try:
            yield
        except ip_probe.ProbeError as exc:
            raise QualityError(409, str(exc)) from None
        finally:
            self.busy.release()

    def observe(self, body):
        services = body.get("services", [])
        if "services" in body and (not isinstance(services, list) or not services
                or len(services) > len(ip_services.TARGETS)
                or not all(isinstance(k, str) and k in ip_services.TARGETS for k in services)
                or len(set(services)) != len(services)):
            raise QualityError(400, "服务检测项无效")
        if body == {"kind": "web"}:
            ref = None
        elif (set(body) - {"services"} == {"kind", "ref"} and body["kind"] == "node" and
              isinstance(body["ref"], str) and re.fullmatch("[0-9a-f]{64}", body["ref"])):
            ref = body["ref"]
        else:
            raise QualityError(400, "请选择已发布节点或 Web 出口")
        with self._exclusive():
            key = self.history.node_key(ref) if ref and self.history.store else None
            data = ip_probe.observe(self.config, ref, services) if services else ip_probe.observe(self.config, ref)
            if key:
                with contextlib.suppress(sqlite3.Error, OSError):
                    self.history.observed(key, ref, data)
            handle = secrets.token_urlsafe(16)
            _put(self.observations, handle, (data, key), TTL)
            return {**data, "id": handle}

    def _binding(self, handle, ip):
        item, key = _get(self.observations, handle) or (None, None)
        if key and self.history.node_key(item["node_ref"]) != key:
            raise QualityError(409, "订阅已更新，请重新检测")
        if not item or not any(s.get("ip") == ip for s in item["echoes"] + item.get("after", [])):
            raise QualityError(409, "出口记录已过期或地址不匹配，请重新检测")
        raw = ip_probe.resolve(self.config, item["node_ref"], live=False) if item["node_ref"] else None
        return item, raw

    def recall(self, handles):
        if (not isinstance(handles, list) or not 0 < len(handles) <= MAX_SNAPSHOTS
                or not all(isinstance(h, str) and re.fullmatch(r"[A-Za-z0-9_-]{22}", h) for h in handles)
                or len(set(handles)) != len(handles)):
            raise QualityError(400, "无效的报告引用")
        # No DNS, probes or provider requests. One profile read covers all records in this tab.
        refs = {ref for ref, _ in network.published_nodes(network._profile(self.config))}
        with self.snapshot_lock:
            return {h: report for h in handles if (report := _get(self.snapshots, h))
                    and report["observation"]["node_ref"] in refs}

    def _record_results(self, rows, credentials, *, manual_check=False):
        for name, row in rows.items():
            if not row["cached"] and row.get("checked_at") and row.get("retry_after"):
                self.resume[name] = time.monotonic() + row["retry_after"]
        self.key_store.record(rows, credentials, manual_check=manual_check)

    def key_status(self):
        _, info = self.key_store.snapshot()
        for name, item in info.items():
            wait = self.resume.get(name, 0) - time.monotonic()
            if wait > 0:
                item["retry_after"] = max(item.get("retry_after", 0), int(wait) + 1)
        return info

    def change_key(self, body):
        # Serialize saves with lookups. A response using the old credentials cannot win a race.
        with self._exclusive():
            if not self.key_store.update(body):
                raise QualityError(409, "密钥已变化或权限异常，请重新确认")
            self._credentials()
            if self.history.store and body["source"] in ip_limits.PROVIDERS:
                ip_limits.reset_auth(self.history, body["source"])
            return self.key_status()

    def verify_key(self, body):
        return self.check_source(body, verify=True)

    def check_source(self, body, *, verify=False):
        name, action = body.get("source"), "verify" if verify else "check"
        if (set(body) != {"source", "revision", action} or body[action] is not True
                or not isinstance(name, str) or name not in (ip_keys.FILES if verify else ip_sources.NAMES)):
            raise ValueError
        with self._exclusive():
            credentials = self._credentials()
            state, revision, key = credentials[name]
            # An anonymous check must never silently start using a newly saved key.
            if (state == "unsafe" or (state == "configured") != verify or body["revision"] != revision):
                raise QualityError(409, "密钥已变化，请重新确认")
            # Fixed public samples only. This never probes a node or adds a report.
            target = 13335 if name == "radar" else "1.1.1.1"
            row = self._fetch(name, target, key, confirm=True, connect_only=not verify and name in ip_sources.KEY_REQUIRED)
            self._record_results({name: row}, credentials, manual_check=True)
            status = self.key_status()
            if status[name]["revision"] != revision:
                raise QualityError(409, "密钥已变化，请重新确认")
            return status

    def _credentials(self):
        credentials, info = self.key_store.snapshot()
        for name, (state, revision, _) in credentials.items():
            if info[name].get("retry_after"):
                self.resume[name] = time.monotonic() + info[name]["retry_after"]
            if name in self.revisions and self.revisions[name] != revision:
                if name == "radar":
                    self.radar.clear()
                # Replace one cache row without changing already displayed reports or snapshots.
                for _, rows in self.reports.values():
                    rows[name] = {"id": name, "name": ip_sources.NAMES[name], "cached": False,
                                  "state": "unconfigured" if name in ("radar", "abuse") and
                                  state != "configured" else "changed"}
            self.revisions[name] = revision
        return credentials

    def _fetch(self, name, target, key, *, confirm=False, connect_only=False):
        shared = self.history.store and name in ip_limits.PROVIDERS
        gate = self.gates.slots[name] if shared else contextlib.nullcontext()
        with gate:
            start = time.monotonic()
            wait = self.resume.get(name, 0) - start
            base = {"id": name, "name": ip_sources.NAMES[name], "cached": False}
            if shared and wait <= 0:
                try:
                    wait = ip_limits.reserve(self.history, name, bool(key), False, confirm=confirm, pause=time.sleep)
                except (sqlite3.Error, OSError):
                    return {**base, "state": "offline"}
                if wait < 0:
                    return {**base, "state": "denied"}
            if wait > 0:
                # Do not stamp a skipped request as another failed check.
                self.resume[name] = start + wait
                return {**base, "state": "limited", "retry_after": int(wait) + 1}
            port = mixed_port(self.config)
            row = (ip_sources.check_connection(name, port) if connect_only else
                   ip_sources.lookup(name, target, key, port=port))
            if shared:
                with contextlib.suppress(sqlite3.Error, OSError):
                    ip_limits.record(self.history, name, row, "manual", start, confirm=confirm)
            return {**base, "checked_at": util.iso(),
                    "elapsed_ms": round(1000 * (time.monotonic() - start)), **row}

    def _traffic(self, origins, source, old, key):
        asn = origins[0] if len(origins) == 1 else None
        radar = {"id": "radar", "name": ip_sources.NAMES["radar"], "asn": asn, "cached": False}
        cached = _get(self.radar, asn)
        if not asn:
            radar["state"] = "multiple" if origins else "no_asn"
        elif not key:
            radar["state"] = "unconfigured"
        elif source and source != "radar":
            # A single-source retry never submits another request on the user's behalf.
            if old["radar"].get("asn") == asn:
                radar = {**old["radar"], "cached": True}
            else:
                radar["state"] = "ready"
        elif cached and not source:
            radar = {**cached, "cached": True}
        else:
            radar.update(self._fetch("radar", asn, key))
            if radar["state"] in ("ok", "empty"):
                _put(self.radar, asn, radar, 3600)
        return radar

    def _results(self, ip, source):
        old = _get(self.reports, ip)
        if source and not old:
            raise QualityError(409, "结果已过期，请重新检测")
        rows = {}
        credentials = self._credentials()
        keys = {name: item[2] for name, item in credentials.items()}
        with ThreadPoolExecutor(max_workers=len(IP_SOURCES)) as pool:
            pending = {}
            for name in IP_SOURCES:
                if old and ((source and name != source) or (not source and old[name]["state"] in ("ok", "unsupported"))):
                    rows[name] = {**old[name], "cached": True}
                elif name in credentials and credentials[name][0] == "unsafe":
                    rows[name] = {"id": name, "name": ip_sources.NAMES[name], "cached": False,
                                  "state": "unsafe", "checked_at": util.iso()}
                else:
                    pending[name] = pool.submit(self._fetch, name, ip, keys.get(name, ""))
            # A confirmed BGP result fixes the Radar scope. Overlap that lookup with
            # GeoIP and registration, without adding workers or querying a guessed ASN.
            if "ripe" in pending:
                rows["ripe"] = pending.pop("ripe").result()
            if rows["ripe"]["state"] == "ok":
                rows["radar"] = self._traffic(rows["ripe"]["asns"], source, old, keys["radar"])
            for name, job in pending.items():
                rows[name] = job.result()

        origins = _origins(rows)
        if "radar" not in rows:
            rows["radar"] = self._traffic(origins, source, old, keys["radar"])
        self._record_results(rows, credentials)
        if not old:
            _put(self.reports, ip, rows, TTL)
        else:
            old.update(rows)  # Keep the original expiry even if the user repeatedly opens the same IP.
        providers = [rows[name] for name in ip_sources.NAMES]
        return {"ip": ip, "asns": origins, "providers": providers, "checked_at": util.iso(),
                "cached": all(row["cached"] for row in rows.values() if row["state"] == "ok")
                and any(row["state"] == "ok" for row in rows.values())}

    def query(self, ip, *, source=None, observation=None):
        try:
            ip = ip_sources.public_ip(ip)
        except ValueError:
            raise QualityError(400, "请输入单个公网 IPv4 或 IPv6 地址") from None
        if source is not None and (not isinstance(source, str) or source not in ip_sources.NAMES):
            raise QualityError(400, "未知数据来源")
        with self._exclusive():
            if observation is not None:
                self._binding(observation, ip)
            result = self._results(ip, source)
            raw = None
            if observation is not None:
                result["observation"], raw = self._binding(observation, ip)
            # An outage must not overwrite a usable report or extend its lifetime.
            if any(row["state"] == "ok" for row in result["providers"]):
                try:
                    expected = _get(self.observations, observation)[1] if raw else None
                    result["history"] = self.history.save(result, raw, retry=bool(source), expected=expected)
                except (sqlite3.Error, OSError):
                    result["history_error"] = "未能在本机保存报告，请检查存储空间和权限"
            else:
                result["history_error"] = "数据源均未返回有效结果，本次未更新历史报告"
            with self.snapshot_lock:
                # Legacy tab handles must never recall a superseded report.
                if result.get("history"):
                    for key, (_, old) in list(self.snapshots.items()):
                        if old["ip"] == ip or (raw and old["observation"]["node_ref"] == result["observation"]["node_ref"]):
                            del self.snapshots[key]
                if raw:
                    _put(self.snapshots, observation, result, SNAPSHOT_TTL, MAX_SNAPSHOTS)
            return result
