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


def domain(server):
    host = server.lower().rstrip(".")
    label, _, suffix = host.partition(".")
    if (len(host) > 253 or not re.fullmatch(r"[a-z0-9][a-z0-9-]{14,61}[a-z0-9]", label)
            or len(set(label)) < 8 or label.startswith("xn--")
            or ("-" in label and not re.search(r"[a-z0-9]{8,}", label))
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", suffix)
            or suffix.endswith((".internal", ".lan", ".local", ".localhost", ".arpa"))
            or not _suffixes().privatesuffix(suffix)):
        return None
    return suffix


def _candidates(config, nodes, pin=None):
    names = Counter(n.original_name for n in nodes)
    hosts = Counter(n.proxy["server"].lower().rstrip(".") for n in nodes)
    secret = config["server"]["sub_token"].encode()
    for i, node in enumerate(nodes):
        params = formats.connection_parameters(node.proxy)
        host = params.pop("server")
        suffix = domain(host)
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
            a = prior[j].proxy["server"].partition(".")[0].lower()
            b = nodes[i].proxy["server"].partition(".")[0].lower()
            # Reject sequential renumbering and changes to a short shard identifier.
            if sum(x != y for x, y in zip(a, b)) * 2 < max(len(a), len(b)):
                continue
            matches[pool].append((i, j))
        changes[pool] += 1
    for pool, batch in matches.items():
        if changes[pool] >= 3 and changes[pool] * 2 > totals[pool]:
            yield from batch
