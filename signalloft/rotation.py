"""Recognize batches of changing DNS labels within one verified remote subscription."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections import Counter, defaultdict
from functools import lru_cache

from publicsuffixlist import PublicSuffixList

from . import formats


@lru_cache(maxsize=1)
def _suffixes():
    # Offline list shipped with the existing dependency, including shared hosting suffixes.
    return PublicSuffixList()


def domain(server, *, stable=False):
    host = server.lower().rstrip(".")
    label, _, suffix = host.partition(".")
    if not stable and (not re.fullmatch(r"[a-z0-9][a-z0-9-]{14,61}[a-z0-9]", label)
                       or len(set(label)) < 8 or ("-" in label and not re.search(r"[a-z0-9]{8,}", label))):
        return None
    if (len(host) > 253 or label.startswith("xn--") or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", label)
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", suffix)
            or suffix.endswith((".internal", ".lan", ".local", ".localhost", ".arpa"))
            or not _suffixes().privatesuffix(suffix)):
        return None
    return suffix


def _candidates(config, nodes, pin=None, *, stable=False):
    names = Counter(n.original_name for n in nodes)
    hosts = Counter(n.proxy["server"].lower().rstrip(".") for n in nodes)
    secret = config["server"]["sub_token"].encode()
    for i, node in enumerate(nodes):
        params = formats.connection_parameters(node.proxy)
        host = params.pop("server")
        suffix = domain(host, stable=stable)
        name = node.original_name
        # A legacy restriction may narrow recognition, never bypass the batch check.
        if pin is not None and (not isinstance(pin, str) or suffix != pin.lower()):
            continue
        if (not suffix or hosts[host] != 1 or not name or names[name] != 1
                or re.fullmatch(re.escape(node.protocol.upper()) + r" \d+", name)
                or params.get("skip-cert-verify", False) is not False
                or not any(params.get(k) for k in ("password", "uuid", "token"))):
            continue
        # Keep the *entire* suffix, original name, types, list order and all non-host fields.
        data = json.dumps([node.source_id, name, suffix, params], sort_keys=True, separators=(",", ":"))
        mark = hmac.new(secret, b"rotation-row\0" + data.encode(), hashlib.sha256).hexdigest()
        scope = node.source_id.encode() + b"\0"
        pool = hmac.new(secret, b"rotation-pool\0" + scope + suffix.encode(), hashlib.sha256).hexdigest()
        address = hmac.new(secret, b"rotation-host\0" + scope + host.encode(), hashlib.sha256).hexdigest()
        yield i, pool, mark, address


def unselected(config, nodes, chosen):
    """Keep only keyed fingerprints for batch evidence when the user selects a subset."""
    groups = {}
    for i, pool, mark, address in _candidates(config, nodes):
        if i not in chosen:
            groups.setdefault(pool, {})[mark] = address
    return groups


def binding(config, source):
    """Never carry a template approval across a change of feed or subscription key."""
    data = json.dumps([source["id"], source.get("url")]).encode()
    return hmac.new(config["server"]["sub_token"].encode(), b"feed-v1\0" + data, hashlib.sha256).hexdigest()


def _rotated(a, b):
    a, b = a.partition(".")[0].lower(), b.partition(".")[0].lower()
    return sum(x != y for x, y in zip(a, b)) * 2 >= max(len(a), len(b))


def _transition(old, new):
    """Only the reviewed AnyTLS field transitions, never a general list of ignored keys."""
    if (old.protocol != "anytls" or new.protocol != old.protocol or
            (old.region, old.region_group, old.multiplier) != (new.region, new.region_group, new.multiplier)):
        return ()
    a, b = (formats.connection_parameters(n.proxy) for n in (old, new))
    if (not isinstance(a.get("sni"), str) or not a["sni"].strip() or a.get("udp") is not True
            or a.get("disable-sni") or a.get("tls") is False):
        return ()
    a.pop("server")
    b.pop("server")
    fields = []
    if "client-fingerprint" not in a and b.get("client-fingerprint") == "chrome":
        fields.append("client-fingerprint")
        del b["client-fingerprint"]
    if a.get("udp-over-tcp") is True and "udp-over-tcp" not in b:
        fields.append("udp-over-tcp")
        del a["udp-over-tcp"]
    # Typed comparison also distinguishes booleans from integers.
    return tuple(fields) if json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True) else ()


def template_batch(config, source, prior, nodes, evidence, unavailable, missing, old_total):
    """Suggest a complete, uniform batch. Hidden rows count only in the denominator."""
    if not missing or not isinstance(evidence, dict):
        return {}, None
    pin = source.get("rotating_server_suffix")
    old = {prior[j].original_name: (j, pool)
           for j, pool, _, _ in _candidates(config, prior, pin, stable=True)}
    previous_hosts = {n.proxy["server"].lower().rstrip(".") for n in prior}
    new_hosts = {n.proxy["server"].lower().rstrip(".") for n in nodes}
    hidden_hosts = set()
    for group in evidence.values():
        if not isinstance(group, dict) or not all(isinstance(v, str) for v in group.values()):
            return {}, None
        hidden_hosts.update(group.values())
    batch = {}
    transition = None
    for i, pool, _, host in _candidates(config, nodes, pin, stable=True):
        n = nodes[i]
        if i in unavailable or n.original_name not in old or host in hidden_hosts:
            continue
        j, old_pool = old[n.original_name]
        if pool != old_pool:
            continue
        prev = prior[j]
        a, b = (item.proxy["server"].lower().rstrip(".") for item in (prev, n))
        if a != b and (not domain(a) or not domain(b) or a in new_hosts or b in previous_hosts or not _rotated(a, b)):
            continue
        fields = _transition(prev, n)
        if not fields:
            continue
        if transition and transition != (pool, fields):
            return {}, None
        transition = (pool, fields)
        batch[i] = prev
    if len(batch) != missing:
        return {}, None
    pool, fields = transition
    suffix = domain(next(iter(batch.values())).proxy["server"], stable=True)
    total = sum(domain(n.proxy["server"], stable=True) == suffix for n in prior) + len(evidence.get(pool, {}))
    # A snapshot without evidence for every hidden address cannot rule out reuse.
    if len(batch) < 3 or len(batch) * 2 <= total or len(prior) + len(hidden_hosts) != old_total:
        return (batch if len(batch) == len(prior) else {}), None
    return batch, {"version": 1, "protocol": "anytls", "feed": binding(config, source),
                   "pool": pool, "fields": list(fields)}


def pairs(config, prior, nodes, evidence, unavailable, pin=None):
    """Yield selected pairs only when a majority of the same pool changes together."""
    if not isinstance(evidence, dict):
        return
    old = list(_candidates(config, prior, pin))
    new = list(_candidates(config, nodes, pin))
    previous = {mark: (j, address) for j, _, mark, address in old}
    old_hosts = {address for _, _, _, address in old}
    new_hosts = {address for _, _, _, address in new}
    totals = Counter(pool for _, pool, _, _ in old)
    for pool, hidden in evidence.items():
        if not isinstance(hidden, dict) or not all(isinstance(v, str) for v in hidden.values()):
            return
        # Missing and changed rows still count towards the size of the previous pool.
        totals[pool] += len(hidden)
        old_hosts.update(hidden.values())
    changes = Counter()
    matches = defaultdict(list)
    for i, pool, mark, address in new:
        j, before = previous.get(mark, (None, evidence.get(pool, {}).get(mark)))
        if before is None or address in old_hosts or before in new_hosts:
            continue
        if j is not None:
            if i in unavailable:
                continue
            # Reject sequential renumbering and changes to a short shard identifier.
            if not _rotated(prior[j].proxy["server"], nodes[i].proxy["server"]):
                continue
            matches[pool].append((i, j))
        changes[pool] += 1
    for pool, batch in matches.items():
        if changes[pool] >= 3 and changes[pool] * 2 > totals[pool]:
            yield from batch
