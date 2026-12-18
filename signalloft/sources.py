from __future__ import annotations

import copy
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .regions import FLAG_RE, detect_region, strip_region_label

# 部分订阅按 User-Agent 返回不同格式，优先请求 Clash YAML。
UA = "clash-verge/v2.4.4"

TARGET_REGIONS = ("香港", "台湾", "新加坡", "美国", "日本")


@dataclass
class SourceFetch:
    ok: bool
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    error: str = ""
    url: str = ""
    attempts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Node:
    name: str
    source_id: str
    source_label: str
    region: str
    region_group: str
    protocol: str
    original_name: str
    multiplier: float
    proxy: dict[str, Any]


def _clean_extra(value: str) -> str:
    value = value.strip()
    value = value.replace(",", "，").replace("|", "/")
    value = re.sub(r"[\r\n\t]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def parse_name(source_id: str, original: str, protocol: str,
               region_overrides: dict[str, str] | None = None) -> tuple[str, list[str], float]:
    original = str(original or "").strip()
    protocol = str(protocol or "unknown").strip().lower()
    region = detect_region(original, region_overrides)

    # Preserve the evidence on conflicting routes instead of choosing the first hint.
    rest = original if region == "待确认" else FLAG_RE.sub(" ", original).strip()
    match = re.match(r"^\[([^\]]+)\]\s*(.*)$", rest)
    if match and match[1].strip().lower() == protocol:
        rest = match[2]
    # Some providers prefix Chinese names with V. Keep VN, VIP and Vancouver.
    rest = re.sub(r"^[Vv]\s*(?=[\u3400-\u9fff])", "", rest)
    rest = strip_region_label(rest, region).strip(" \t\r\n-_/|")
    extras = [_clean_extra(p) for p in re.split(r"[|/]", rest) if p.strip()]

    multiplier = advertised_multiplier(original)
    return region, extras, 1.0 if multiplier is None else multiplier


_RATE = re.compile(
    r"(?<![a-z0-9.])(?:[x×](\d{1,4}(?:\.\d+)?)|(\d{1,4}(?:\.\d+)?)[x×倍]|倍率\s*[:=]?\s*(\d{1,4}(?:\.\d+)?))(?![a-z0-9.])",
    re.I,
)


def advertised_multiplier(name: str) -> float | None:
    """Use the highest explicit label. An unmarked node keeps the historical 1x default."""
    return max((float(m[m.lastindex]) for m in _RATE.finditer(unicodedata.normalize("NFKC", name))), default=None)


def canonical_name(label: str, region: str, protocol: str, extras: list[str]) -> str:
    base = f"{label}-{region}|{protocol}"
    for extra in extras:
        base += f"|{extra}"
    return base


def region_group(region: str) -> str:
    return region if region in TARGET_REGIONS else "其他"


def unique_name(base: str, seen: set[str]) -> str:
    name = base
    number = 2
    while name in seen:
        name = f"{base}-{number}"
        number += 1
    seen.add(name)
    return name


def relabel_cached(nodes: list[Node], overrides: dict | None) -> bool:
    """Reclassify only the selected rows, preserving unaffected collision suffixes."""
    changed = []
    rate_changed = False
    reserved = set()
    for node in nodes:
        region, extras, rate = parse_name(node.source_id, node.original_name, node.protocol, overrides)
        if node.multiplier != rate:
            node.multiplier = rate
            rate_changed = True
        base = canonical_name(node.source_label, region, node.protocol, extras)
        # A selection may have retained only the second of two identically named rows.
        prefix, _, suffix = node.name.rpartition("-")
        same_name = node.name == base or (prefix == base and suffix.isdecimal())
        if same_name and region == node.region and node.region_group == region_group(region):
            reserved.add(node.name)
            continue
        node.region = region
        node.region_group = region_group(region)
        changed.append((node, base))
    for node, base in changed:
        node.name = node.proxy["name"] = unique_name(base, reserved)
    return bool(changed) or rate_changed


def canonicalize_nodes(source_id: str, label: str, raw_proxies: list[dict[str, Any]], region_overrides: dict[str, str] | None = None) -> tuple[list[Node], list[dict[str, Any]]]:
    nodes: list[Node] = []
    skipped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_proxies:
        if not isinstance(raw, dict):
            skipped.append({"reason": "not a mapping"})
            continue
        original = str(raw.get("name") or "").strip()
        protocol = str(raw.get("type") or "").strip().lower()
        if not original or not protocol:
            skipped.append({"name": original, "reason": "missing name or type"})
            continue
        try:
            region, extras, multiplier = parse_name(source_id, original, protocol, region_overrides)
            name = unique_name(canonical_name(label, region, protocol, extras), seen)
            proxy = copy.deepcopy(raw)
            proxy["name"] = name
            nodes.append(Node(
                name=name,
                source_id=source_id,
                source_label=label,
                region=region,
                region_group=region_group(region),
                protocol=protocol,
                original_name=original,
                multiplier=multiplier,
                proxy=proxy,
            ))
        except Exception as exc:  # keep one bad node from breaking a subscription
            skipped.append({"name": original, "reason": str(exc)})
    return nodes, skipped


def parse_userinfo(headers: dict[str, str]) -> dict[str, int]:
    raw = ""
    for key, value in headers.items():
        if key.lower() == "subscription-userinfo":
            raw = value
            break
    result: dict[str, int] = {}
    if not raw:
        return result
    for part in raw.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip().lower()
        if key not in ("upload", "download", "total", "expire"):
            continue
        try:
            number = int(float(value.strip()))
            if 0 <= number <= 2**63 - 1:
                result[key] = number
        except (ValueError, OverflowError):
            continue
    return result


def node_to_dict(node: Node) -> dict[str, Any]:
    return {
        "name": node.name,
        "source_id": node.source_id,
        "source_label": node.source_label,
        "region": node.region,
        "region_group": node.region_group,
        "protocol": node.protocol,
        "original_name": node.original_name,
        "multiplier": node.multiplier,
        "proxy": node.proxy,
    }


def node_from_dict(data: dict[str, Any]) -> Node:
    return Node(
        name=data["name"],
        source_id=data["source_id"],
        source_label=data["source_label"],
        region=data["region"],
        region_group=data["region_group"],
        protocol=data["protocol"],
        original_name=data["original_name"],
        multiplier=float(data.get("multiplier", 1.0)),
        proxy=data["proxy"],
    )
