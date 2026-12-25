"""Read-only network snapshots and fixed reachability checks."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import secrets
import subprocess
import time
from urllib.parse import quote, urlencode, urlsplit

import yaml

from . import build, clash_api, ip_services, monitor, sites, sources, util, verge
from .config import current_profile_path, mixed_port
from .regions import display_region, region_info
from .state import StateStore

TARGETS = {
    "latency": "https://www.gstatic.com/generate_204",
    "connectivity": sites.SITES["google"].url,
    "cloudflare": sites.SITES["cf"].url,
}


def _run(*argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=1.5,
                              check=False).stdout
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return ""


def _field(text, name):
    match = re.search(r"^\s*" + re.escape(name) + r"\s*:\s*(\S+)", text, re.M)
    return match[1] if match else ""


def _address(value, *, public=False):
    try:
        addr = ipaddress.ip_address(str(value))
    except ValueError:
        return ""
    if public and (not addr.is_global or addr.is_multicast or addr.is_reserved):
        return ""
    return str(addr)


def local_network(view="all", *, proxy_ports=()):
    if view not in ("home", "exits", "all"):
        raise ValueError
    proxy = _run("/usr/sbin/scutil", "--proxy")
    route = _run("/sbin/route", "-n", "get", "default") if view != "exits" else ""
    interface = _field(route, "interface")
    local = ""
    if re.fullmatch(r"[a-zA-Z]+\d+", interface):
        local = _address(_run("/usr/sbin/ipconfig", "getifaddr", interface).strip())
    ports = []
    if view != "home" and proxy_ports:
        targets = ",".join(map(str, proxy_ports))
        listeners = _run("/usr/sbin/lsof", "-nP", "-a", f"-iTCP:{targets}", "-sTCP:LISTEN", "-Fn")
        ports = [{"port": p, "listening": bool(re.search(rf"^n[^\n]*:{p}$", listeners, re.M))}
                 for p in proxy_ports]
    proxies = {}
    for kind in ("HTTP", "HTTPS", "SOCKS"):
        host = _field(proxy, kind + "Proxy")
        port = _field(proxy, kind + "Port")
        proxies[kind] = {
            "enabled": _field(proxy, kind + "Enable") == "1",
            "address": f"{host}:{port}" if re.fullmatch(r"[\w.:-]+", host) and port.isdigit() else "",
        }
    return {
        "available": bool(proxy), "proxies": proxies, "interface": interface,
        "local": local, "gateway": _address(_field(route, "gateway")),
        "ports": ports,
    }


def _read_profile(config):
    try:
        with current_profile_path(config).open("rb") as stream:
            raw = stream.read(build.MAX_PROFILE_BYTES + 1)
        if len(raw) > build.MAX_PROFILE_BYTES:
            return {}, ""
        doc = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        if isinstance(doc, dict):
            return doc, hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError, yaml.YAMLError):
        pass
    return {}, ""


def _profile(config):
    return _read_profile(config)[0]


_REF_KEY = secrets.token_bytes(32)


def published_nodes(doc):
    """Bind a row to this exact published proxy list, including any same-name replacements."""
    proxies = doc.get("proxies") or []
    data = json.dumps(proxies, ensure_ascii=False, default=str, separators=(",", ":")).encode()
    version = hashlib.sha256(data).digest()
    for index, raw in enumerate(proxies):
        ref = hmac.digest(_REF_KEY, version + index.to_bytes(8, "big"), "sha256").hex()
        yield ref, raw


def _resolve(name, proxies):
    path = []
    while name and name not in path and len(path) < 32:
        path.append(name)
        current = proxies.get(name)
        if not current:
            return path, name if name in ("DIRECT", "REJECT") else ""
        if not current.get("all") and not current.get("now"):
            return path, name
        name = current.get("now")
    return path, ""


def _latency(info):
    # The kernel's aggregate history also contains unrelated manual URL tests.
    extra = info.get("extra") or {}
    records = []
    for url in (TARGETS["latency"], "http://www.gstatic.com/generate_204"):
        history = (extra.get(url) or {}).get("history") or []
        if history:
            entry = history[-1]
            instant = util.parse_iso(entry.get("time"))
            if instant and instant.tzinfo:
                records.append((instant, entry, url))
    if not records:
        return {"delay": None, "measured": None, "alive": None, "baseline": None}
    _, last, url = max(records, key=lambda item: item[0])
    delay = last.get("delay")
    valid = type(delay) is int and delay > 0
    return {"delay": delay if valid else None, "measured": last["time"],
            "alive": valid, "baseline": urlsplit(url).scheme.upper()}


def _upstreams(dns):
    hosts = []
    for value in dns.get("nameserver") or []:
        try:
            host = urlsplit(value if "://" in value else "//" + value).hostname
        except (TypeError, ValueError):
            continue
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def snapshot(config, store, *, include_system=True):
    """Expose published display fields only. Never serialize a proxy or controller object."""
    doc, version = _read_profile(config)
    published = store.state.get("profile_hash")
    if published and published != version:
        doc, version = {}, ""
    registry = monitor.load_registry(store, config)
    proxies = (clash_api.request(config, "/proxies", timeout=2) or {}).get("proxies", {})
    settings = clash_api.request(config, "/configs", timeout=2) if proxies else {}
    evidence = verge.runtime_evidence(doc, proxies)
    loaded = proxies if evidence else verge.runtime_nodes(doc, proxies)
    if version and build._published_text(current_profile_path(config), version) is None:
        evidence = ""
        loaded = {}
    nodes, groups, hidden_groups = [], [], []
    for ref, raw in published_nodes(doc):
        name = raw["name"]
        node = registry.get(name)
        info = loaded.get(name, {})
        # Use the published region even when a newer source override is pending.
        location = region_info(node.region) if node else display_region(name)
        nodes.append({
            "node_ref": ref, "name": name, "source": node.source_label if node else "",
            "protocol": raw.get("type", ""), **location,
            "area": node.region_group if node else "其他",
            "multiplier": node.multiplier if node else None,
            "multiplier_known": bool(node and sources.advertised_multiplier(node.original_name) is not None),
            "loaded": bool(info),
            **_latency(info),
        })
    for raw in doc.get("proxy-groups") or []:
        name = raw["name"]
        path, target = _resolve(name, proxies if evidence else {})
        item = {"name": name, "kind": raw.get("type"), "path": path,
                "target": target, "members": len(raw.get("proxies", []))}
        # 隐藏的地区自动组仍在内核路径中，面板只列出可见组；但链路里的隐藏组
        # 需要 kind / 选项数才能显示。运行标记组不是策略组，不进入这份元数据。
        if raw.get("hidden"):
            if not re.fullmatch(r"SignalLoft-[0-9a-f]{32}", name):
                hidden_groups.append({**item, "hidden": True})
            continue
        groups.append(item)
    mode = (settings or {}).get("mode")
    # GLOBAL belongs to the core. Only expose a verified, published destination.
    global_target = ""
    if mode == "global" and evidence:
        _, candidate = _resolve("GLOBAL", proxies)
        if any(n["loaded"] and n["name"] == candidate for n in nodes):
            global_target = candidate
    # Match both native GeoSite rules and their inline compatibility replacements.
    categories = ("cn", "category-ai-cn", "category-ai-!cn", "google")
    aliases = {"signalloft-" + key.replace("!", "non-"): key for key in categories}
    policies = dict.fromkeys((*categories, "MATCH"), "")
    for rule in doc.get("rules", []):
        if not isinstance(rule, str):
            continue
        parts = rule.split(",")
        if parts[0] == "MATCH" and len(parts) == 2:
            policies["MATCH"] = parts[1]
            break
        if len(parts) < 3 or parts[0] not in ("GEOSITE", "RULE-SET"):
            continue
        key = aliases.get(parts[1], parts[1]) if parts[0] == "RULE-SET" else parts[1]
        if key in categories and not policies[key]:
            policies[key] = parts[2]
    dns = doc.get("dns") or {}
    return {
        "ok": True, "nodes": nodes, "groups": groups, "hidden_groups": hidden_groups,
        "profile_version": version,
        "system": local_network(proxy_ports=config.get("local", {}).get("proxy_ports", ())) if include_system else None,
        "sites": sites.catalog(),
        "mode": mode, "global_target": global_target, "connected": bool(proxies), "runtime": evidence,
        "dns": {"mode": dns.get("enhanced-mode"), "servers": _upstreams(dns)},
        "policies": policies,
    }


def connections(config):
    data = clash_api.request(config, "/connections", timeout=2)
    return connection_view(data, time.monotonic())


def connection_view(data, sampled_at):
    if not data:
        return {"ok": True, "connected": False, "items": []}
    rows = []
    for conn in data.get("connections") or []:
        meta = conn.get("metadata") or {}
        host = str(meta.get("host") or meta.get("sniffHost") or "")
        if not re.fullmatch(r"[\w.:-]{1,253}", host):
            host = _address(meta.get("destinationIP"))
        rows.append({"host": host, "chains": (conn.get("chains") or [])[:32],
                     "down": conn.get("download", 0), "up": conn.get("upload", 0)})
    return {"ok": True, "connected": True, "items": rows, "down": data.get("downloadTotal"),
            "up": data.get("uploadTotal"), "at": sampled_at}


def _verdict(before, after, url, delay):
    if not before or not after or not before.get("id") or before["id"] != after.get("id"):
        return "unknown"
    old = ((before.get("extra") or {}).get(url) or {}).get("history") or []
    state = (after.get("extra") or {}).get(url) or {}
    new = state.get("history") or []
    # Mihomo 1.19 retains ten samples per URL.
    if not new or len(new) != min(len(old) + 1, 10):
        return "unknown"
    # Exactly one appended sample, allowing rotation of a full series.
    if new[:-1] != old[len(old) - len(new) + 1:]:
        return "unknown"
    last = new[-1]
    when = util.parse_iso(last.get("time"))
    if not when or not when.tzinfo:
        return "unknown"
    if old:
        prev = util.parse_iso(old[-1].get("time"))
        if not prev or not prev.tzinfo or prev >= when:
            return "unknown"
    if state.get("alive") is False and last.get("delay") == 0:
        return "failed"
    if state.get("alive") is True and type(delay) is int and delay > 0 and delay == last.get("delay"):
        return "passed"
    return "unknown"


def _marker_loaded(config, marker):
    if not marker:
        return True
    info = clash_api.request(config, "/proxies/" + marker, timeout=2)
    return verge.marker_matches(marker, info)


def probe(config, name, kind, *, store=None, version=None):
    if not isinstance(name, str) or not isinstance(kind, str) or kind not in TARGETS:
        raise ValueError
    if name in ("", ".", ".."):
        raise ValueError
    store = store or StateStore(config)
    version, groups, protocol = store.probe_context(name, version)
    marker = verge.runtime_marker(groups)
    params = urlencode({"timeout": 6000, "url": TARGETS[kind], "expected": "204"})
    path = f"/proxies/{quote(name, safe='')}"
    before = clash_api.request(config, path, timeout=2)
    answer = after = None
    if (verge.matches_node(name, protocol, before) and before.get("id")
            and _marker_loaded(config, marker)):
        # The controller lookup can block while another thread publishes a replacement.
        store.probe_version(name, version)
        answer = clash_api.request(config, f"{path}/delay?{params}", timeout=8)
        after = clash_api.request(config, path, timeout=2)
        if not verge.matches_node(name, protocol, after) or not _marker_loaded(config, marker):
            after = None
    store.probe_version(name, version)
    delay = (answer or {}).get("delay")
    state = _verdict(before, after, TARGETS[kind], delay)
    return {"ok": True, "kind": kind, "checked_at": util.now().isoformat(timespec="microseconds"),
            "state": state, "delay": delay if state == "passed" else None}


def _web(config):
    port = mixed_port(config)
    if port is None:
        return {}
    conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=8)
    try:
        conn.set_tunnel("www.cloudflare.com", 443)
        conn.request("GET", "/cdn-cgi/trace", headers={"Accept": "text/plain"})
        with conn.getresponse() as response:
            if response.status != 200:
                return {}
            parts = dict(line.split("=", 1) for line in response.read(4096).decode().splitlines()
                         if "=" in line)
            ip = _address(parts.get("ip"), public=True)
            cc = parts.get("loc", "")
            return {"ip": ip, "country": cc if re.fullmatch("[A-Z]{2}", cc) else ""} if ip else {}
    finally:
        conn.close()


def _dns(config):
    # This public name answers with the address of the recursive resolver seen by Akamai.
    result = clash_api.request(config, "/dns/query?name=whoami.akamai.net&type=A", timeout=8)
    if not result or result.get("Status") != 0:
        return {}
    addresses = [_address(r.get("data"), public=True) for r in result.get("Answer", [])
                 if r.get("type") == 1]
    return {"servers": list(dict.fromkeys(filter(None, addresses)))} if any(addresses) else {}


def diagnose(config, kind):
    if kind == "routes":
        return ip_services.daily_routes(config)
    if isinstance(kind, str) and kind in sites.SITES:
        return sites.check(config, kind)
    if kind not in ("web", "dns"):
        raise ValueError
    start = time.monotonic()
    try:
        data = _web(config) if kind == "web" else _dns(config)
    except (OSError, UnicodeError, http.client.HTTPException):
        data = {}
    return {"ok": True, "available": bool(data), **data, "checked_at": util.iso(),
            "elapsed": round(1000 * (time.monotonic() - start))}
