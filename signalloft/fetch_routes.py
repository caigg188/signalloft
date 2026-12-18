"""Bind fetch routes only to previously imported, selected connections."""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import formats, subscriptions
from .formats import FormatError
from .regions import region_info


@dataclass(frozen=True)
class Route:
    proxy: dict
    display: dict


def catalog(config, srcs, load_cache, *, for_sources=None):
    """One immutable input snapshot per batch. Never resolve by display name or endpoint."""
    # Status polling and refresh need only the pinned connections, not the whole picker.
    wanted = None if for_sources is None else {
        s["fetch_node"] for s in for_sources if pinned(s) and isinstance(s.get("fetch_node"), str)
    }
    routes = {}
    if wanted == set():
        return routes
    for source in srcs:
        sid = source["id"]
        for i, node in enumerate(subscriptions.cached_nodes(load_cache(sid)), 1):
            if node.source_id != sid:
                continue
            try:
                ref = subscriptions.identity(config, node)
                if wanted is not None and ref not in wanted:
                    continue
                # Legacy caches can predate today's local-file and dialer restrictions.
                raw = {**node.proxy, "name": node.original_name}
                # Older VLESS snapshots may carry an unset optional flow as YAML null.
                # Keep the original identity and normalize only this temporary copy.
                if raw.get("type") == "vless" and raw.get("flow") is None:
                    raw.pop("flow", None)
                proxy = formats.validate_node(raw, i)
                view = {
                    "ref": ref, "source": sid, "label": source["label"],
                    "manual": source.get("kind") == "manual",
                    "name": proxy["name"], "canonical": node.name, **region_info(node.region),
                }
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                continue
            routes.setdefault(ref, Route(proxy, view))
            if wanted is not None and len(routes) == len(wanted):
                return routes
    return routes


def pinned(source):
    return source.get("fetch_order") in (["node"], ["node", "proxy"])


def resolve(source, routes):
    ref = source.get("fetch_node")
    return routes.get(ref) if pinned(source) and isinstance(ref, str) else None


def settings(mode, *, legacy=False):
    if isinstance(mode, dict):
        if (set(mode) != {"ref", "fallback"} or type(mode["fallback"]) is not bool
                or not isinstance(mode["ref"], str) or not re.fullmatch(r"[0-9a-f]{64}", mode["ref"])):
            raise FormatError("请重新选择拉取节点")
        return {"fetch_order": ["node", "proxy"] if mode["fallback"] else ["node"], "fetch_node": mode["ref"]}
    if mode not in ("direct", "proxy", "direct,proxy") and not (legacy and mode == "proxy,direct"):
        raise FormatError("请检查订阅拉取方式")
    return {"fetch_order": mode.split(",")}


def require(source, routes):
    if pinned(source) and not resolve(source, routes):
        raise FormatError("指定节点已失效，请重新选择拉取节点")


def status(source, routes):
    if pinned(source):
        route = resolve(source, routes)
        return {"mode": "node", "fetch_node": route.display if route else None,
                "fallback": "proxy" in source["fetch_order"]}
    order = source.get("fetch_order")
    return {"mode": ",".join(order) if order in (
        ["direct"], ["proxy"], ["direct", "proxy"], ["proxy", "direct"]) else ""}
