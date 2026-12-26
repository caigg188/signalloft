"""Fetch and select nodes for all sources."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from collections import Counter
from contextlib import ExitStack
from urllib.parse import urlsplit

from . import formats, isolated, quota, rotation, sources
from .formats import FormatError

MAX_BYTES = 20 * 1024 * 1024


def remote_url(value):
    try:
        parsed = urlsplit(value)
        if (
            len(value) > 8192
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.fragment
            or parsed.port == 0
            or not re.fullmatch(r"[a-zA-Z0-9.:\-]+", parsed.hostname)
            or re.search(r"[\s\\\x00-\x1f\x7f]", value)
        ):
            raise ValueError
        host = parsed.hostname.rstrip(".").lower()
        if host.endswith(("localhost", ".local", ".internal")):
            raise ValueError
        try:
            addr = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host:
                raise ValueError from None
        else:
            if not public(addr):
                raise ValueError
        return parsed
    except ValueError:
        raise FormatError("请使用不含登录凭据的公网 HTTPS 订阅地址") from None


def public(addr):
    return addr.is_global and not (
        addr.is_multicast
        or addr.is_reserved
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_unspecified
        or getattr(addr, "ipv4_mapped", None)
        or getattr(addr, "sixtofour", None)
    )


def local_proxy(value):
    """Reject invalid proxy settings before any DNS or connection attempt."""
    try:
        if not isinstance(value, str) or re.search(r"[\s\\\x00-\x1f\x7f]", value):
            raise ValueError
        proxy = urlsplit(value)
        if (
            proxy.scheme != "http" or proxy.hostname not in ("localhost", "127.0.0.1", "::1")
            or proxy.port == 0 or proxy.netloc.endswith(":") or proxy.username is not None
            or proxy.path not in ("", "/") or proxy.query or proxy.fragment
        ):
            raise ValueError
        return proxy
    except ValueError:
        raise FormatError("请配置有效的本机 HTTP 代理") from None


class PinnedHTTPS(http.client.HTTPSConnection):
    """Resolve once. For CONNECT, send the vetted IP, retaining TLS SNI and Host."""

    def __init__(self, host, port, target, proxy, timeout, auth=None):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self.auth = auth
        self.target = target
        self.proxy = local_proxy(proxy) if proxy is not None else None

    def connect(self):
        if self.proxy:
            ip = f"[{self.target}]" if ":" in self.target else self.target
            headers = {"Proxy-Authorization": "Basic " + self.auth} if self.auth else {}
            self.set_tunnel(ip, self.port, headers=headers)
            self.sock = socket.create_connection((self.proxy.hostname, self.proxy.port or 80), self.timeout)
            self._tunnel()
        else:
            self.sock = socket.create_connection((self.target, self.port), self.timeout)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


class TransportError(FormatError):
    """A different network path can help. Never retry rejected content or certificates."""


def download(url, proxy=None, *, via=None):
    parsed = remote_url(url)
    host, port = parsed.hostname, parsed.port or 443
    deadline = time.monotonic() + 30
    try:
        addresses = list(dict.fromkeys(a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
        if not addresses or not all(public(ipaddress.ip_address(ip)) for ip in addresses):
            raise FormatError("地址解析到本机、保留或内网地址，请粘贴节点内容")
        addresses.sort(key=lambda ip: ":" in ip)
        path = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
        with ExitStack() as stack:
            auth = None
            if via is not None:
                config, node = via
                rules = [f"IP-CIDR,{ip}/{'128' if ':' in ip else '32'},CHECK,no-resolve" for ip in addresses[:3]]
                try:
                    port_number, auth = stack.enter_context(isolated.session(config, node, rules, "fetch"))
                except Exception:
                    # Startup and local validation failures must not trigger a network downgrade.
                    raise FormatError("无法启动指定节点，请检查本机内核或更换节点") from None
                proxy = f"http://127.0.0.1:{port_number}"
            return _request(parsed, addresses[:3], path, proxy, auth, deadline)
    except FormatError:
        raise
    except ssl.SSLError:
        raise FormatError("HTTPS 证书或握手验证失败") from None
    except (OSError, http.client.HTTPException) as exc:
        reason = "连接超时" if isinstance(exc, TimeoutError) else "网络连接失败"
        raise TransportError(reason) from None
    except (UnicodeError, ValueError):
        raise FormatError("无法拉取订阅，请检查链接和拉取方式") from None


def _request(parsed, addresses, path, proxy, auth, deadline):
    host, port = parsed.hostname, parsed.port or 443
    for target in addresses:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        conn = PinnedHTTPS(host, port, target, proxy, min(remaining, 10), auth)
        try:
            try:
                conn.connect()
            except ssl.SSLError:
                raise
            except OSError:
                if target != addresses[-1]:
                    continue
                raise
            sock = conn.sock
            conn.request(
                "GET",
                path,
                headers={"Host": parsed.netloc, "User-Agent": sources.UA, "Accept-Encoding": "identity"},
            )
            with conn.getresponse() as resp:
                if 300 <= resp.status < 400:
                    raise FormatError("订阅地址发生跳转，请粘贴最终 HTTPS 地址")
                if resp.status != 200:
                    raise FormatError(f"拉取失败，HTTP {resp.status}")
                if resp.length is not None and resp.length > MAX_BYTES:
                    raise FormatError("订阅超过 20 MiB")
                body = bytearray()
                # read1 closes the last socket reference for a fixed-length
                # Connection: close response. Don't settimeout again at EOF.
                while resp.length != 0 and len(body) <= MAX_BYTES:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    sock.settimeout(min(remaining, 10))
                    block = resp.read1(min(MAX_BYTES + 1 - len(body), 65536))
                    if not block:
                        break
                    body.extend(block)
                if len(body) > MAX_BYTES:
                    raise FormatError("订阅超过 20 MiB")
                if resp.length:
                    raise TransportError("订阅下载不完整")
                headers = {"subscription-userinfo": resp.getheader("subscription-userinfo", "")}
                for field in quota.HEADERS:
                    if value := resp.getheader(field, ""):
                        headers[field] = value
                return body.decode("utf-8-sig"), headers
        finally:
            conn.close()


def fetch(source, proxy, progress=None, *, config=None, route=None):
    order = source.get("fetch_order", ["direct", "proxy"])
    if not isinstance(order, (list, tuple)) or tuple(order) not in (
        ("direct",), ("proxy",), ("direct", "proxy"), ("proxy", "direct"), ("node",), ("node", "proxy")
    ):
        return sources.SourceFetch(ok=False, error="请检查订阅拉取方式")
    attempts = []
    for mode in order:
        if progress:
            progress(mode)
        started = time.monotonic()
        step = {"mode": mode}
        attempts.append(step)
        try:
            if mode == "node":
                if route is None or config is None or route.display["ref"] != source.get("fetch_node"):
                    step["missing"] = True
                    raise FormatError("节点已失效，请更换拉取节点")
                step["node"] = {k: route.display[k] for k in ("name", "label", "country")}
                raw, headers = download(source["url"], via=(config, route.proxy))
            else:
                if mode == "proxy":
                    try:
                        local_proxy(proxy)
                    except FormatError as exc:
                        raise TransportError(str(exc)) from None
                raw, headers = download(source["url"], proxy if mode == "proxy" else None)
        except FormatError as exc:
            step["error"] = str(exc)
            if not isinstance(exc, TransportError):
                break
        else:
            return sources.SourceFetch(ok=True, body=raw, headers=headers, attempts=attempts)
        finally:
            step["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    labels = {"direct": "直连", "proxy": "代理", "node": "指定节点"}
    error = "，".join(labels[a["mode"]] + " · " + a["error"] for a in attempts)
    return sources.SourceFetch(ok=False, error=error, attempts=attempts)


def parse(src, body, headers):
    names = []
    fmt, items, skips = formats.parse(body, node_names=names)
    nodes, other = sources.canonicalize_nodes(src["id"], src["label"], items, src.get("region_overrides"))
    if not nodes or other:
        raise FormatError("节点名称或分组无效")
    usage = sources.parse_userinfo(headers)
    if 0 < usage.get("expire", 0) <= time.time():
        raise FormatError("订阅已过期，请更新后再试")
    return {
        "nodes": nodes,
        "skipped": skips,
        "format": fmt,
        "usage": usage,
        "reset_date": quota.detect(headers, names),
        "raw_count": len(items) + len(skips),
        "available": len(nodes),
    }


def identity(config, node, endpoint=False):
    return connection_identity(config, node.source_id, node.proxy, endpoint)


def connection_identity(config, source_id, raw, endpoint=False):
    proxy = formats.connection_parameters(raw)
    if endpoint:
        proxy = {k: proxy[k] for k in ("type", "server", "port")}
    data = json.dumps([source_id, proxy], sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(config["server"]["sub_token"].encode(), b"node\0" + data, hashlib.sha256).hexdigest()


def stabilize_names(nodes, cache, overrides, rotated_names=None):
    """Reserve surviving connections' old suffixes before assigning names to newcomers."""
    if not cache:
        return
    prior = {}
    for row in cache["nodes"]:
        try:
            key = json.dumps(formats.connection_parameters(row["proxy"]), sort_keys=True)
        except (KeyError, TypeError, AttributeError):
            continue  # Older caches can contain other node types.
        prior.setdefault(key, row["name"])
    reserved, pending = set(), []
    for node in nodes:
        name = prior.get(json.dumps(formats.connection_parameters(node.proxy), sort_keys=True))
        if name is None and rotated_names:
            name = rotated_names.get(node.original_name)
        _, extras, _ = sources.parse_name(node.source_id, node.original_name, node.protocol, overrides)
        base = sources.canonical_name(node.source_label, node.region, node.protocol, extras)
        prefix, _, suffix = (name or "").rpartition("-")
        if name and name not in reserved and (name == base or (prefix == base and suffix.isdecimal())):
            node.name = node.proxy["name"] = name
            reserved.add(name)
        else:
            pending.append((node, base))
    for node, base in pending:
        preferred = base if node.name in reserved else node.name
        node.name = node.proxy["name"] = sources.unique_name(preferred, reserved)


def key_id(config):
    return hmac.new(config["server"]["sub_token"].encode(), b"selection-key-v1", hashlib.sha256).hexdigest()


def policy_current(config, nodes, policy):
    if not policy:
        return True
    if "key_id" in policy:
        return policy["key_id"] == key_id(config)
    # An older policy carries no key version. Require positive evidence before expanding it.
    known = set(policy["include"]) | set(policy.get("exclude", [])) | set(policy.get("endpoints", []))
    return any(identity(config, n) in known or identity(config, n, True) in known for n in nodes)


def _excluded_name(config, node):
    data = json.dumps([node.source_id, node.original_name]).encode()
    return hmac.new(config["server"]["sub_token"].encode(), b"excluded-name\0" + data, hashlib.sha256).hexdigest()


def selection(config, nodes, selected, future, *, source=None, previous=None):
    excluded = [n for i, n in enumerate(nodes) if i not in selected]
    policy = {
        "key_id": key_id(config),
        "future": future,
        "include": [identity(config, n) for i, n in enumerate(nodes) if i in selected],
        "exclude": [identity(config, n) for n in excluded] if future else [],
        "endpoints": sorted({identity(config, n, True) for n in excluded}) if future else [],
    }
    # Keep exclusions even while a provider is temporarily omitting those rows.
    previous = previous or {}
    if future and previous.get("future"):
        for key in ("exclude", "endpoints"):
            restored = {identity(config, nodes[i], key == "endpoints") for i in selected}
            policy[key] = sorted(set(policy[key]).union(set(previous[key]) - restored))
    if source and source.get("kind", "remote") == "remote":
        policy["feed"] = rotation.binding(config, source)
        if previous.get("strategy") == "strict":
            policy["strategy"] = "strict"
        elif previous.get("feed") == policy["feed"] and previous.get("template_grant"):
            policy["template_grant"] = previous["template_grant"]
        # An excluded sibling sharing a name also makes rotation ambiguous for a locked selection.
        blocked = set(previous.get("excluded_names", []))
        blocked.difference_update(_excluded_name(config, nodes[i]) for i in selected)
        blocked.update(_excluded_name(config, n) for n in excluded)
        policy["excluded_names"] = sorted(blocked)
    return policy


def cached_nodes(cache):
    if not cache:
        return []
    try:
        result = [sources.node_from_dict(row) for row in cache["nodes"]]
        for node in result:
            proxy = formats.connection_parameters(node.proxy)
            if not all(k in proxy for k in ("type", "server", "port")):
                return []
        return result
    except (AttributeError, ValueError, KeyError, TypeError):
        return []


def authorized(config, source, policy):
    grant = policy.get("template_grant") or {}
    return bool(isinstance(grant, dict) and grant.get("version") == 1 and grant.get("protocol") == "anytls"
                and grant.get("feed") == policy.get("feed") == rotation.binding(config, source)
                and policy.get("strategy") != "strict" and policy.get("key_id") == key_id(config))


def _differences(prior, nodes, kinds):
    """Only fixed categories may leave the comparison, never arbitrary field names or values."""
    counts = Counter(n.original_name for n in prior)
    old = {n.original_name: n for n in prior if counts[n.original_name] == 1}
    names = Counter(n.original_name for n in nodes)
    labels = {"server", "type", "port", "sni", "skip-cert-verify", "alpn", "udp",
              "udp-over-tcp", "client-fingerprint", "ip-version"}
    fields = {}
    for i, (n, kind) in enumerate(zip(nodes, kinds)):
        prev = old.get(n.original_name)
        if kind not in ("suggested", "changed", "ambiguous") or not prev or names[n.original_name] != 1:
            continue
        a, b = (formats.connection_parameters(row.proxy) for row in (prev, n))
        changes = set()
        for key in a.keys() | b.keys():
            if key not in a or key not in b or json.dumps(a[key], sort_keys=True) != json.dumps(b[key], sort_keys=True):
                changes.add(key if key in labels else "auth" if key in ("password", "token", "uuid") else "other")
        if (prev.region, prev.region_group, prev.multiplier) != (n.region, n.region_group, n.multiplier):
            changes.add("region-rate")
        fields[i] = sorted(changes)
    return fields


def compare(config, nodes, policy, cache=None, *, managed=False, source=None, pins=(), skipped=0):
    """Share exact matches and change detection between automatic sync and the editor."""
    prior = cached_nodes(cache)
    same_source = bool(nodes) and all(n.source_id == nodes[0].source_id for n in prior)
    verified = (same_source and (not cache or bool(prior)) and (not managed or bool(policy and prior))
                and policy_current(config, prior or nodes, policy))
    if source and policy and policy.get("feed") and policy["feed"] != rotation.binding(config, source):
        verified = False
    remote = (verified and prior and cache.get("validated") is True and source
              and source.get("kind", "remote") == "remote" and (policy or not source.get("managed"))
              and all(n.source_id == source["id"] for n in nodes))
    prior_keys = [identity(config, n) for n in prior]
    previous = set(prior_keys)
    policy = policy or {"include": [], "future": True}
    include = set(policy["include"])
    exclude = set(policy.get("exclude", []))
    blocked = set(policy.get("endpoints", []))
    keys = [identity(config, n) for n in nodes]
    lost_pins = (set(pins) & previous) - set(keys)
    endpoints = [identity(config, n, True) for n in nodes]
    old_endpoints = Counter(identity(config, n, True) for n in prior)
    new_endpoints = Counter(endpoints)
    baseline = previous or include
    found = baseline.intersection(keys) if verified else set()
    rotated_names = {}
    excluded_rows = set()
    uncertain = set()
    potential = set()
    batch, grant = {}, None
    old_total = (cache or {}).get("raw_count", len(prior)) - len((cache or {}).get("skipped", []))
    if remote:
        potential = {i for i, n in enumerate(nodes) if rotation.domain(n.proxy["server"])}
        excluded_names = set(policy.get("excluded_names", []))
        excluded_rows = {i for i, n in enumerate(nodes) if _excluded_name(config, n) in excluded_names}
        new_names = Counter(n.original_name for n in nodes)
        # Old policies cannot associate a rotating address with an excluded name.
        legacy_exclusions = bool(exclude and "excluded_names" not in policy)
        exact_names = {n.original_name for n, key in zip(prior, prior_keys) if key in found}
        conflicts = {i for i, n in enumerate(nodes) if n.original_name in exact_names or new_names[n.original_name] != 1}
        uncertain = potential if legacy_exclusions else conflicts & potential
    if potential:
        unavailable = excluded_rows | conflicts | {
            i for i in potential if keys[i] in found
            or keys[i] in exclude or endpoints[i] in old_endpoints or endpoints[i] in blocked
            or new_endpoints[endpoints[i]] != 1
        }
        for i, j in rotation.pairs(config, prior, nodes, cache.get("rotation_evidence", {}),
                                   unavailable, source.get("rotating_server_suffix")):
            # Alias only for this comparison. Publish the real address and never rebind a pinned route.
            keys[i] = prior_keys[j]
            found.add(prior_keys[j])
            rotated_names[nodes[i].original_name] = prior[j].name
    if (remote and previous - found and not legacy_exclusions and policy.get("strategy") != "strict"
            and len(previous) == len(prior) and policy.get("key_id") == key_id(config)
            and cache.get("feed") == policy.get("feed") == rotation.binding(config, source)):
        # An unchanged endpoint may be its own predecessor. The batch check rejects swaps.
        taken = found | include | exclude
        reserved = excluded_rows | conflicts | {
            i for i, key in enumerate(keys) if key in taken
            or endpoints[i] in blocked or new_endpoints[endpoints[i]] != 1
        }
        batch, grant = rotation.template_batch(config, source, prior, nodes, cache.get("rotation_evidence", {}),
                                                reserved, len(previous - found), old_total)
    lost = bool(baseline and not found)
    unresolved_names = {n.original_name for n, key in zip(prior, prior_keys) if key not in found} if not batch else set()
    chosen, kinds = set(), []
    for i, (key, endpoint) in enumerate(zip(keys, endpoints)):
        if not verified:
            kind = "unknown"
        elif i in batch:
            kind = "suggested"
        elif key in found:
            kind = "retained"
            chosen.add(i)
        elif i in excluded_rows and nodes[i].original_name in unresolved_names:
            kind = "ambiguous"
        elif key in exclude or i in excluded_rows:
            kind = "excluded"
        elif not lost and key in include and endpoint not in blocked and i not in uncertain:
            # A recycled connection from an older generation cannot override an explicit exclusion.
            kind = "returning"
            chosen.add(i)
        elif endpoint in old_endpoints or endpoint in blocked:
            # Even a unique endpoint only suggests a candidate. Never restore by name.
            kind = "changed" if old_endpoints[endpoint] == new_endpoints[endpoint] == 1 else "ambiguous"
        elif (nodes[i].original_name in unresolved_names or i in uncertain
              or (unresolved_names and (rotated_names or i in potential))):
            kind = "ambiguous"
        else:
            kind = "new"
            if policy["future"] and not lost and not batch:
                chosen.add(i)
        kinds.append(kind)
    fields = _differences(prior, nodes, kinds) if remote else {}
    counts = Counter(kinds)
    approved = bool(grant and grant == policy.get("template_grant"))
    auto = (approved and not lost_pins and len(nodes) == old_total
            and skipped <= len(cache.get("skipped", []))
            and counts["retained"] + len(batch) == len(prior)
            and not (set(counts) - {"retained", "suggested", "excluded"}))
    review = {
        "previous": len(baseline), "available_before": old_total, "available": len(nodes),
        "matched": len(found), "suggested": len(batch), "missing": len(baseline - found) - len(batch),
        "new": counts["new"], "excluded": counts["excluded"], "rotated": len(rotated_names),
        "skipped": skipped, "pinned": len(lost_pins), "can_remember": bool(grant),
        "approved": approved, "auto": auto,
        "fields": sorted({field for changes in fields.values() for field in changes}),
    }
    rotated_names.update({nodes[i].original_name: n.name for i, n in batch.items()})
    return {
        "review": review, "changes": fields, "grant": grant, "suggested": set(batch),
        "chosen": chosen, "kinds": kinds, "verified": verified, "rotated_names": rotated_names,
        "previous": len(baseline), "matched": len(found), "missing": len(baseline - found),
    }


def matching(config, nodes, policy):
    return compare(config, nodes, policy)["chosen"]


def selected(config, parsed, chosen, *, remote):
    nodes = parsed["nodes"]
    filtered = {**parsed, "nodes": [n for i, n in enumerate(nodes) if i in chosen]}
    if remote and len(chosen) < len(nodes):
        filtered["rotation_evidence"] = rotation.unselected(config, nodes, chosen)
    return filtered


class SelectionIssue(FormatError):
    def __init__(self, message, code, parsed=None, review=None):
        super().__init__(message)
        self.code, self.parsed, self.review = code, parsed, review


def apply(config, parsed, policy, cache=None, *, source=None, pins=()):
    if not policy and not (cache or {}).get("validated"):
        # Legacy caches predating checked import have no verified selection baseline.
        return parsed
    comparison = compare(config, parsed["nodes"], policy, cache, source=source, pins=pins,
                         skipped=len(parsed["skipped"]))
    chosen = comparison["chosen"]
    review = comparison["review"]
    if review["pinned"]:
        raise SelectionIssue("指定拉取节点将失效，请核对选择", "pinned", parsed, review)
    if comparison["suggested"]:
        if not review["auto"]:
            raise SelectionIssue("订阅参数批量变化，请核对原选择", "template", parsed, review)
        chosen.update(comparison["suggested"])
    if not chosen:
        if policy and policy.get("key_id") and policy["key_id"] != key_id(config):
            raise SelectionIssue("选择密钥已更换，已暂停同步，请重新选择节点", "key_changed", parsed, review)
        raise SelectionIssue("已选节点全部失配，请重新选择", "mismatch", parsed, review)
    if comparison["missing"] and any(k in ("changed", "ambiguous") for k in comparison["kinds"]):
        raise SelectionIssue("已选节点参数变化，请调整节点确认", "parameters", parsed, review)
    result = selected(config, parsed, chosen, remote=source is not None)
    result["rotated_names"] = comparison["rotated_names"]
    result["review"] = review
    return result


def revision_base(srcs, state):
    data = [srcs, state.get("profile_hash"), state.get("publication"), state.get("selections")]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def revision(srcs, state, sid=None, *, base=None):
    generation = state.get("sources", {}).get(sid, {}).get("generation", 0)
    data = [base or revision_base(srcs, state), sid, generation]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def manual(src):
    items = src["items"]
    nodes, skips = sources.canonicalize_nodes(src["id"], src["label"], items, src.get("region_overrides"))
    if not nodes or skips:
        raise FormatError("请检查手动来源")
    return {
        "nodes": nodes,
        "skipped": [],
        "format": src.get("format", "手动"),
        "usage": {},
        "raw_count": len(items),
        "available": len(items),
    }
