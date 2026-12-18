"""Read-only observations. Raw endpoints and process paths never leave this module."""
from __future__ import annotations

import datetime as dt
import ipaddress
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from publicsuffixlist import PublicSuffixList

from . import network
from .config import DEFAULT_MIXED_PORT, load_sources

HOUR = 3_600_000
UNKNOWN = "unknown"
DIRECT = "direct"
OTHER = "@other"
MAX_COUNTER = 2**63 - 1


def counter(n):
    return type(n) is int and 0 <= n <= MAX_COUNTER


@lru_cache(maxsize=1)
def suffixes():
    # Uses the list distributed with the wheel, including PRIVATE, without I/O over HTTP.
    return PublicSuffixList(accept_unknown=False)


def website(host):
    if not isinstance(host, str) or not 0 < len(host) <= 254:
        return ""
    try:
        if host.count(":") == 1:
            host, port = host.split(":")
            if not re.fullmatch(r"[0-9]{1,5}", port) or not 0 < int(port) < 65536:
                return ""
        host = host.lower().removesuffix(".").encode("idna").decode("ascii")
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]+", host):
            return ""
        if host.endswith((".local", ".lan", ".arpa", ".internal")):
            return ""
        try:
            ipaddress.ip_address(host)
            return ""
        except ValueError:
            return suffixes().privatesuffix(host) or ""
    except (UnicodeError, ValueError):
        return ""


def process_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[\w .+()\-]{1,96}", value):
        return ""
    name = value.strip()
    return "" if name.lower() in ("unknown", "null", "n/a", "-", ".") else name


def native_app(meta):
    path = meta.get("processPath")
    if isinstance(path, str):
        bundle = re.search(r"/([^/]+)\.app/Contents/", path)
        if bundle and (name := process_name(bundle[1])):
            return name
    return process_name(meta.get("process")) or (process_name(Path(path).name) if isinstance(path, str) else "")


def client_port(meta, inbound=DEFAULT_MIXED_PORT):
    if (inbound is None or meta.get("network") != "tcp" or str(meta.get("inboundPort")) != str(inbound)
            or meta.get("sourceIP") != "127.0.0.1"
            or meta.get("inboundIP") not in ("127.0.0.1", "", None)):
        return ""
    port = str(meta.get("sourcePort", ""))
    return port if port.isdigit() and len(port) <= 5 else ""


def client_processes(inbound=DEFAULT_MIXED_PORT):
    """Only unique client-side sockets of this user, never the proxy end."""
    if inbound is None:
        return {}
    text = network._run("/usr/sbin/lsof", "-nP", "+c", "0", "-a", "-u", str(os.getuid()),
                        f"-iTCP@127.0.0.1:{inbound}", "-sTCP:ESTABLISHED", "-Fpcn")
    clients = defaultdict(set)
    pid = name = ""
    for line in text.splitlines():
        if line.startswith("p"):
            pid, name = line[1:], ""
        elif line.startswith("c"):
            name = process_name(line[1:])
        elif match := re.fullmatch(rf"n127\.0\.0\.1:(\d+)->127\.0\.0\.1:{inbound}", line):
            clients[match[1]].add((pid, name))
    return {port: next(iter(found))[1] for port, found in clients.items() if len(found) == 1}


def physical_ports():
    text = network._run("/usr/sbin/networksetup", "-listallhardwareports")
    ports = {}
    kind = ""
    for line in text.splitlines():
        if line.startswith("Hardware Port:"):
            kind = "Wi-Fi" if "Wi-Fi" in line else "以太网" if "Ethernet" in line else ""
        elif kind and (m := re.fullmatch(r"Device: (en\d+)", line)):
            ports[m[1]] = kind
    return ports


def interface_counters(ports):
    values = {}
    for line in network._run("/usr/sbin/netstat", "-ibn").splitlines():
        cols = line.split()
        if len(cols) < 10 or cols[0] not in ports or not cols[2].startswith("<Link#"):
            continue
        if not cols[-5].isdigit() or not cols[-2].isdigit():
            continue
        pair = int(cols[-5]), int(cols[-2])
        if all(counter(n) for n in pair):
            values[ports[cols[0]] + " " + cols[0]] = (cols[2], pair)
    return values


def published_index(nodes, groups, digest):
    owners = {}
    protocols = {}
    for node in nodes:
        protocols[node.name] = node.protocol
        if owners.setdefault(node.name, node.source_id) != node.source_id:
            owners[node.name] = ""
    return {"hash": digest, "owners": owners, "protocols": protocols, "groups": [g["name"] for g in groups]}


def load_index(config, store):
    state = store.state
    current = state.get("usage_index") or {}
    if not current or current.get("hash") != state.get("profile_hash"):
        # First upgrade: only use cache entries that exactly match published proxies.
        doc = network._profile(config)
        published = {p["name"]: p for p in doc.get("proxies") or []}
        owners = {}
        for src in load_sources(config):
            for row in (store.load_source_cache(src["id"]) or {}).get("nodes", []):
                name = row.get("name")
                if name in published and row.get("proxy") == published[name]:
                    if owners.setdefault(name, src["id"]) != src["id"]:
                        owners[name] = ""
        current = {"owners": owners, "groups": [g["name"] for g in doc.get("proxy-groups") or []]}
    owners = dict(current["owners"])
    groups = set(current["groups"])
    served = state.get("served_usage_index") or {}
    if served and served.get("hash") == state.get("clash", {}).get("last_served_hash"):
        groups.update(served["groups"])
        for name, sid in served["owners"].items():
            if owners.setdefault(name, sid) != sid:
                owners[name] = ""
    return owners, groups


def resolve(chains, index):
    owners, groups = index
    if not isinstance(chains, list) or not chains or not all(isinstance(n, str) for n in chains):
        return UNKNOWN, "", ""
    node = chains[0]
    group = next((g for g in reversed(chains[1:]) if g in groups), "")
    if any((g not in groups and g != "GLOBAL") or g in owners for g in chains[1:]):
        return UNKNOWN, "", group
    if node == "DIRECT":
        return DIRECT, "", group
    if node not in groups and owners.get(node):
        return "s:" + owners[node], node, group
    return UNKNOWN, "", group


@dataclass(frozen=True)
class Connection:
    totals: tuple[int, int]
    route: str
    node: str
    group: str
    site: str
    app: str
    port: str
    inner: bool = False


@dataclass
class Frame:
    wall: int
    mono: float
    session: object
    totals: tuple[int, int]
    live: dict


def continuous(prev, cur, max_gap):
    if prev is None or prev.session != cur.session:
        return False
    elapsed = cur.mono - prev.mono
    wall = (cur.wall - prev.wall) / 1000
    return (0 < elapsed <= max_gap and 0 < wall <= max_gap and abs(elapsed-wall) < 1
            and all(b >= a for a, b in zip(prev.totals, cur.totals)))


def frame(data, wall, mono, session, settings, index, prev=None, helpers=None, *, inbound=DEFAULT_MIXED_PORT):
    totals = data.get("downloadTotal"), data.get("uploadTotal")
    if not all(counter(n) for n in totals):
        return None
    cur = Frame(wall, mono, session, totals, {})
    prior = prev.live if continuous(prev, cur, 6) else {}
    candidates = []
    for raw in data.get("connections") or []:
        if not isinstance(raw, dict):
            continue
        key = raw.get("id"), raw.get("start")
        pair = raw.get("download"), raw.get("upload")
        if not all(isinstance(x, str) and 0 < len(x) <= 100 for x in key) or not all(counter(x) for x in pair):
            continue
        meta = raw.get("metadata") or {}
        if not isinstance(meta, dict):
            continue
        old = prior.get(key)
        route, node, group = ((old.route, old.node, old.group) if old else resolve(raw.get("chains"), index))
        site = app = port = ""
        if settings["sites"]:
            site = (old.site if old else "") or website(meta.get("host")) or website(meta.get("sniffHost"))
        if settings["apps"]:
            port = client_port(meta, inbound) if settings["helper"] else ""
            app = native_app(meta) or (old.app if old and port == old.port else "")
        candidates.append((key, Connection(pair, route, node, group, site, app, port, meta.get("type") == "Inner")))
    counts = Counter(c.port for _, c in candidates if c.port)
    ids = Counter(k for k, _ in candidates)
    for key, c in candidates:
        if ids[key] != 1:
            continue
        # Helper results are tied to a specific ID AND the socket on both sides of lsof.
        if c.port and counts[c.port] != 1:
            # Include ambiguous IDs in this check even though they are omitted from live.
            c = replace(c, port="")
        if helpers and c.port and not c.app and key in prior:
            name = helpers.get((key, c.port))
            if name and prior[key].port == c.port:
                c = replace(c, app=name)
        cur.live[key] = c
    return cur


def match_helpers(current, tried=frozenset(), *, inbound=DEFAULT_MIXED_PORT, observations=None):
    counts = Counter(c.port for c in current.live.values() if c.port)
    wanted = [(k, c.port) for k, c in current.live.items() if not c.app and c.port and counts[c.port] == 1]
    if not any(client not in tried for client in wanted):
        return {}
    names = client_processes(inbound)
    if observations is not None:
        observations.append(names)  # Also recheck existing labels without another lsof.
    return {(k, port): names[port] for k, port in wanted if names.get(port)}


def new_since(start, prev, cur):
    try:
        t = dt.datetime.fromisoformat(start)
        return t.tzinfo is not None and prev.wall < t.timestamp() * 1000 <= cur.wall
    except (ValueError, OverflowError, OSError):
        return False


def site_gap(meta):
    """Classify a missing website without recording the input."""
    value = meta.get("host") or meta.get("sniffHost")
    if not value:
        return "site_no_host"
    if isinstance(value, str):
        host = value.rsplit(":", 1)[0] if value.count(":") == 1 or "]:" in value else value
        try:
            ipaddress.ip_address(host.strip("[]"))
            return "site_ip"
        except ValueError:
            pass
    return "site_invalid"


def changes(prev, cur):
    """Reconcile each direction independently. Snapshots aren't atomic."""
    detail = [Counter(), Counter()]
    for k, c in cur.live.items():
        old = prev.live.get(k)
        if not old and not new_since(k[1], prev, cur):
            continue
        tags = c.route, c.node, c.group, c.site, c.app
        for i, n in enumerate(c.totals):
            diff = n - (old.totals[i] if old else 0)
            if diff > 0:
                detail[i][tags] += diff
    conflict = False
    for i, part in enumerate(detail):
        budget = cur.totals[i] - prev.totals[i]
        if part.total() > budget:
            conflict = True
            part.clear()
        if budget > part.total():
            part[UNKNOWN, "", "", "", ""] += budget - part.total()
    return detail, conflict


def split_bytes(part, duration, elapsed):
    first = Counter({k: n * duration // elapsed for k, n in part.items()})
    extra = part.total() * duration // elapsed - first.total()
    for k in sorted(part, key=lambda k: -(part[k] * duration % elapsed))[:extra]:
        first[k] += 1
    return first, part - first


def hourly(start, end, parts):
    """Split only a continuous interval; conserve integer bytes across midnight."""
    boundary = start - start % HOUR + HOUR
    if end <= boundary:
        yield start, end, parts
        return
    left, right = zip(*(split_bytes(p, boundary - start, end - start) for p in parts))
    yield start, boundary, left
    yield boundary, end, right
