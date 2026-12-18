"""Keep the installed GeoSite database intact when it lacks a template category."""

from __future__ import annotations

import re
from pathlib import Path

# Only public, unfiltered categories in the default templates. Never put an
# arbitrary string from a core log or a private template into a diagnostic.
CATEGORIES = frozenset("""
    category-stun category-ai-cn category-ai-!cn category-ai-chat-!cn
    openai anthropic google-gemini google-deepmind github-copilot perplexity
    telegram discord twitter reddit youtube netflix spotify github microsoft-dev
    jetbrains apple google
""".split())


def missing_category(detail):
    # A proxy error may itself contain arbitrary text from the subscription.
    # Only act on the core's missing-list error, for the rule being loaded.
    match = re.fullmatch(
        r'(?:rules\[\d+\] \[geosite,([a-z0-9!-]+),.*?\] error: .*?)?'
        r'list ([a-z0-9!-]+) not found in geosite\.dat',
        detail,
    )
    if match and match[2] in CATEGORIES and match[1] in (None, match[2]):
        return match[2]
    return None


def _fields(data):
    # Mihomo component/geodata/router/config.proto. Only varints and
    # length-delimited fields occur in GeoSiteList, GeoSite and Domain.
    pos = 0

    def number():
        nonlocal pos
        value = 0
        for shift in range(0, 35, 7):
            if pos >= len(data):
                raise ValueError
            byte = data[pos]
            pos += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        raise ValueError

    while pos < len(data):
        tag = number()
        if tag & 7 == 0:
            yield tag >> 3, number()
        elif tag & 7 == 2:
            size = number()
            if pos + size > len(data):
                raise ValueError
            yield tag >> 3, data[pos : pos + size]
            pos += size
        else:
            raise ValueError


def _payload(path, category):
    # Only read the app's resource, never parse a subscription or a user's
    # GeoSite file here. Reject the entire category if any row is unsupported.
    limit = 32 * 1024 * 1024
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError
    types = ("DOMAIN-KEYWORD", "DOMAIN-REGEX", "DOMAIN-SUFFIX", "DOMAIN")
    for key, site in _fields(data):
        if key != 1 or not isinstance(site, bytes):
            raise ValueError
        fields = _fields(site)
        if next(fields, None) != (1, category.upper().encode()):
            continue
        rules = []
        for key, domain in fields:
            if key != 2 or not isinstance(domain, bytes):
                raise ValueError
            row = dict(_fields(domain))
            kind, value = row.get(1, 0), row.get(2)
            if not isinstance(kind, int) or kind >= len(types) or not isinstance(value, bytes):
                raise ValueError
            text = value.decode("utf-8")
            if not text or re.search(r"[,\x00-\x1f]", text):
                raise ValueError
            rules.append(f"{types[kind]},{text}")
        return rules
    return []


def inline_category(profile, clash, category):
    """Replace all routing and DNS references together, preserving precedence."""
    name = "signalloft-" + category.replace("!", "non-")
    key = f"GEOSITE,{category},"
    if (
        category not in CATEGORIES
        or name in profile.get("rule-providers", {})
        or not any(rule.startswith(key) for rule in profile["rules"])
    ):
        return False
    bundled = Path(clash["binary"]).parent.parent / "Resources/resources/geosite.dat"
    active = Path(clash.get("data_dir") or "") / "geosite.dat"
    try:
        if not clash.get("data_dir") or not active.is_file() or active.samefile(bundled):
            return False
        payload = _payload(bundled, category)
    except (OSError, ValueError):
        return False
    if not payload:
        return False
    dns = profile.get("dns") or {}
    policy = dns.get("nameserver-policy") or {}
    updated = {}
    for source, servers in policy.items():
        prefix, _, groups = source.partition(":")
        labels = groups.split(",")
        keys = [source]
        if prefix == "geosite" and category in labels:
            others = [label for label in labels if label != category]
            keys = ["rule-set:" + name]
            if others:
                keys.append("geosite:" + ",".join(others))
        for item in keys:
            if item in updated:
                return False
            updated[item] = servers
    if policy:
        dns["nameserver-policy"] = updated
    profile.setdefault("rule-providers", {})[name] = {
        "type": "inline", "behavior": "classical", "payload": payload,
    }
    profile["rules"] = [
        rule.replace(key, f"RULE-SET,{name},", 1) if rule.startswith(key) else rule
        for rule in profile["rules"]
    ]
    return True
