"""Country-scoped Google health probes for automatic policy groups.

The ordinary region auto groups only measure latency.  A node can be fast and
still have Google classify its exit as CN/HK (送中), which breaks Google
accounts and Antigravity.  This scan uses the same checks as the manual Google
diagnostic and stores the passing nodes per region for ``build_groups``.
"""
from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Any

from . import monitor, util
from .regions import region_info

log = logging.getLogger("signalloft.google_auto")

REGIONS = ("美国", "日本", "新加坡")
GOOGLE_SERVICES = {
    "google.com", "google-204", "gstatic-204", "google-search",
    "accounts", "myaccount", "gmail", "drive", "gemini", "aistudio", "play", "maps",
}
NON_PROXY = {"direct", "pass", "compatible", "reject", "reject-drop", "dns"}
CHECK_TIMEOUT = 12


def candidate_nodes(config: dict, store) -> dict[str, list[Any]]:
    """Return currently published, low-multiplier proxy nodes by region."""
    state = store.state
    owners = (state.get("usage_index") or {}).get("owners") or {}
    max_multiplier = float(config.get("ai", {}).get("max_auto_multiplier", 1))
    result: dict[str, list[Any]] = {region: [] for region in REGIONS}
    for name, node in monitor.load_registry(store, config).items():
        if owners and name not in owners:
            continue
        if node.region_group not in REGIONS or node.protocol in NON_PROXY:
            continue
        if node.multiplier > max_multiplier:
            continue
        result[node.region_group].append(node)
    return result


def due(config: dict, store) -> bool:
    options = config.get("google_auto") or {}
    if not options.get("enabled", True):
        return False
    last = util.parse_iso((store.state.get("google_auto") or {}).get("checked_at"))
    if last is None:
        return True
    try:
        hours = float(options.get("interval_hours", 6))
    except (TypeError, ValueError):
        hours = 6.0
    return util.now() - last >= dt.timedelta(hours=hours)


def scan(config: dict, store) -> dict[str, Any]:
    """Probe every candidate once and persist the per-region passing names.

    A node passes only when all configured Google services succeed, Google
    does not redirect its google.com/search requests to CN/HK, and the
    independent geolocation sources agree with the node's region.
    """
    started = time.monotonic()
    try:
        candidates = candidate_nodes(config, store)
        results: dict[str, dict[str, Any]] = {}
        eligible: dict[str, list[str]] = {region: [] for region in REGIONS}
        for region in REGIONS:
            for node in candidates[region]:
                node_started = time.monotonic()
                try:
                    with monitor.ephemeral_proxy(node, config) as proxy:
                        check = monitor.run_checks_via(
                            proxy, region_info(node.region)["country"],
                            service_names=GOOGLE_SERVICES, timeout=CHECK_TIMEOUT,
                        )
                    ok = bool(check.get("ok"))
                    issues = list(check.get("issues") or [])
                except Exception as exc:  # one broken node must not abort the scan
                    ok = False
                    issues = [f"检测执行失败: {type(exc).__name__}: {exc}"]
                results[node.name] = {
                    "ok": ok,
                    "issues": issues[:8],
                    "elapsed_ms": round((time.monotonic() - node_started) * 1000),
                }
                if ok:
                    eligible[region].append(node.name)
                log.info("google-auto %s %s (%d ms)", "OK" if ok else "FAIL",
                         node.name, results[node.name]["elapsed_ms"])
        payload = {
            "checked_at": util.iso(),
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "eligible": eligible,
            "results": results,
        }
    except Exception as exc:
        log.exception("google-auto scan failed")
        payload = {
            "checked_at": util.iso(),
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "eligible": {region: [] for region in REGIONS},
            "results": {},
            "last_error": f"{type(exc).__name__}: {exc}",
        }
    store.update(lambda state: state.__setitem__("google_auto", payload))
    return payload
