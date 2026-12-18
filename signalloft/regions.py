"""Resolve the region advertised by a proxy name for both publication and display."""
from __future__ import annotations

import json
import re
import unicodedata

from .config import PROJECT_DIR

# Bump when naming rules change so even manual and offline sources get rebuilt.
REGION_VERSION = 1

# Simplified Chinese, English and (where different) traditional Chinese display names.
NAMES = json.loads((PROJECT_DIR / "data/regions.json").read_text(encoding="utf-8"))
_COUNTRY = {names[0]: code for code, names in NAMES.items()}
_LABELS = {
    "HK": "中国香港|中國香港|香港特区|香港特區",
    "MO": "中国澳门|中國澳門|澳门特区|澳門特區",
    "TW": "中国台湾|中國台灣|中國臺灣|臺灣",
    "AE": "阿联酋|阿聯酋",
    "MK": "马其顿|馬其頓",
}
_ALIASES = {
    "HK": "HongKong|HKG|HKBN",
    "MO": "Macau|MFM",
    "TW": "台北|臺北|高雄|新北|Taipei|TPE|TWN",
    "JP": "东京|東京|大阪|横滨|横浜|名古屋|福冈|福岡|Tokyo|Osaka|Nagoya|Fukuoka|NRT|HND|KIX|JPN|TYO",
    "KR": "南韩|韓國|首尔|首爾|仁川|Seoul|Incheon|ICN|KOR",
    "US": ("美國|美西|美东|美東|洛杉矶|洛杉磯|旧金山|舊金山|圣何塞|西雅图|纽约|紐約|芝加哥|达拉斯|"
           "United States of America|USA|Los Angeles|San Francisco|San Jose CA|Seattle|New York|Chicago|Dallas|"
           "LAX|SFO|SJC|NYC|JFK|ORD|DFW|IAD"),
    "GB": "英国|伦敦|倫敦|London|UK|GBR|LHR",
    "SG": "狮城|獅城|Singapore|SGP|SIN",
    "CN": "中国大陆|中國大陸|上海|北京|深圳|广州|廣州|Beijing|Shanghai|Shenzhen|Guangzhou|CHN",
    "AU": "澳洲|悉尼|墨尔本|Sydney|Melbourne|SYD|AUS",
    "CA": "多伦多|温哥华|Toronto|Vancouver|YVR|YYZ",
    "DE": "法兰克福|法蘭克福|柏林|Frankfurt|Berlin|DEU",
    "FR": "巴黎|Paris", "NL": "阿姆斯特丹|Amsterdam|AMS|NLD",
    "IN": "孟买|孟買|新德里|Mumbai|New Delhi|BOM",
    "TH": "曼谷|Bangkok|BKK", "MY": "马来西亚|大马|吉隆坡|Kuala Lumpur|KUL",
    "ID": "印尼|雅加达|Jakarta", "VN": "越南|胡志明市|河内|Hanoi|Ho Chi Minh City",
    "PH": "马尼拉|Manila", "TR": "Turkey|伊斯坦布尔|Istanbul",
    "RU": "莫斯科|Moscow|Russian Federation", "AE": "迪拜|Dubai|UAE|DXB",
    "BR": "圣保罗|São Paulo|Sao Paulo", "CH": "苏黎世|Zurich",
    "NZ": "Auckland", "IT": "米兰|Milan", "ES": "马德里|Madrid",
    "SE": "斯德哥尔摩|Stockholm", "CZ": "Czech Republic", "MX": "墨西哥城|Mexico City",
    "ZA": "约翰内斯堡|Johannesburg", "UA": "基辅|Kyiv", "PL": "华沙|Warsaw",
}


def _normalize(value):
    value = unicodedata.normalize("NFKC", value)
    return re.sub(r"[\s_‐‑–—-]+", " ", value).strip()


_REGION_NAMES = {
    code: sorted([*names, *filter(None, _LABELS.get(code, "").split("|"))], key=len, reverse=True)
    for code, names in NAMES.items()
}
_NAMES = {
    _normalize(name).casefold(): code
    for code, names in _REGION_NAMES.items()
    for name in [*names, *_ALIASES.get(code, "").split("|")] if name
}


# Prefer a complete name (印度尼西亚, South Sudan) to a shorter contained name.
def _pattern(words):
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


_cjk = [word for word in _NAMES if "\u3400" <= word[0] <= "\u9fff"]
_latin = _NAMES.keys() - set(_cjk)
_PLACES = re.compile(rf"(?<![a-z])(?:{_pattern(_latin)})(?![a-z])|{_pattern(_cjk)}", re.I)
FLAG_RE = re.compile("[🇦-🇿]{2}")
_CODE = re.compile(r"(?<![A-Za-z])([a-zA-Z]{2})(?![a-zA-Z])")
# Common protocol, streaming and network tags (SS, NF, YT, TG, CF...) are not
# country evidence. Flags and full names still work for these destinations.
_TAGS = frozenset("AI BT CF GG HY NF SS TG TV WS YT".split())
_AMBIGUOUS = frozenset("AD AS AT BE BY CC CD DO ID IN IO IS IT LA ME NO TO".split())


def _flag_code(flag: str) -> str:
    return "".join(chr(ord(ch) - ord("🇦") + ord("A")) for ch in flag)


def _codes(name: str) -> set[str]:
    found = {_flag_code(flag) for flag in FLAG_RE.findall(name)}
    label = _normalize(name)

    def collect(match):
        code = _NAMES.get(match.group().casefold())
        if code:
            found.add(code)
        return " "

    # Remove matched names before scanning codes, including multi-word names.
    rest = _PLACES.sub(collect, label)
    route = bool(re.search(r"(?:[>→⇒↔]|中转|中轉|轉經|转发|轉發)", label))
    standalone = re.fullmatch(r"[a-zA-Z]{2}(?: ?\d+)?", label)
    for token in _CODE.finditer(rest):
        code = token[1].upper()
        if code not in NAMES or code in _TAGS:
            continue
        after = rest[token.end():]
        if code == "CN" and after.startswith("2"):
            continue
        # Quotas and transfer rates such as "500 GB" are not UK routes.
        if code == "GB" and re.search(r"\d\s*$", rest[:token.start()]):
            continue
        # Ignore words like "in" or "to" in prose and "LA" after a US label.
        if code in _AMBIGUOUS and not route and not (standalone and token[1].isupper()):
            continue
        if not (token[1].isupper() or standalone or route or after[:1].isdigit()):
            # Accept compact or delimited codes like jp01, [tw] and us-fixed.
            # A word in an English sentence ("contact us") is not a code.
            if code not in {"HK", "JP", "SG", "TW", "US", "KR", "DE", "MO", "GB"}:
                continue
            before = rest[:token.start()].rstrip()
            if before and before[-1] not in "[【(]】)|/·" and not re.match(r" ?\d", after):
                continue
        found.add(code)
    return found


def detect_region(name: str, overrides: dict | None = None) -> str:
    """Only an explicit override can resolve contradictory location hints."""
    override = overrides.get(name) if isinstance(overrides, dict) else None
    if override is not None:
        label = str(override).strip()
        normalized = _normalize(label)
        if FLAG_RE.fullmatch(normalized):
            code = _flag_code(normalized)
        else:
            code = _NAMES.get(normalized.casefold(), normalized.upper())
        if code not in NAMES:
            return label or "未知"
    else:
        codes = _codes(name)
        if len(codes) != 1:
            return "待确认" if codes else "未知"
        code = next(iter(codes))
        if code not in NAMES:
            return "未知"
    return NAMES[code][0]


def region_info(region: str) -> dict[str, str]:
    """Only a catalog label may select a flag asset."""
    return {"region": region, "country": _COUNTRY.get(region, "")}


def display_region(name: str, overrides: dict | None = None) -> dict[str, str]:
    return region_info(detect_region(name, overrides))


def strip_region_label(text: str, region: str) -> str:
    """Keep cities, codes and line identifiers such as TW-Balancer-01 intact."""
    for label in _REGION_NAMES.get(_COUNTRY.get(region), ()):
        if "\u3400" <= label[0] <= "\u9fff" and label in text:
            left, _, right = text.partition(label)
            for opening, closing in (("[", "]"), ("【", "】"), ("(", ")"), ("（", "）")):
                if left.endswith(opening) and right.startswith(closing):
                    left, right = left[:-1], right[1:]
                    break
            if left.endswith(("-", "_")):
                return left + right.lstrip(" -_")
            return left + " " + right
    return text
