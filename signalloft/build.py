from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterator

import yaml

from . import geosite
from .formats import FormatError
from .sources import TARGET_REGIONS, Node

BUILTIN_TARGETS = {"DIRECT", "REJECT", "PASS", "COMPATIBLE"}
# Clash Verge 2.6 limits each subscription response, in bytes, before Mihomo sees it.
MAX_PROFILE_BYTES = 4 * 1024 * 1024


def load_rules(path: str | Path, proxy_domains=()) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError("rules.yaml must be a mapping")
    groups = data.get("proxy-groups")
    rules = data.get("rules")
    if not isinstance(groups, list) or not isinstance(rules, list):
        raise ValueError("rules.yaml needs proxy-groups and rules lists")
    if "{{SIGNALLOFT_PROXY_DOMAINS}}" in rules:
        index = rules.index("{{SIGNALLOFT_PROXY_DOMAINS}}")
        rules[index:index + 1] = [f"DOMAIN,{host},⚡ 自动选择" for host in proxy_domains]
    return data


def load_base(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError("base.yaml must be a mapping")
    for forbidden in ("proxies", "proxy-groups", "rules", "mixed-port", "port", "socks-port", "external-controller"):
        data.pop(forbidden, None)
    return data


def build_groups(
    nodes: list[Node], rules_doc: dict[str, Any], ai_preferred: dict[str, str] | None,
    max_auto_multiplier: float = 1.0,
    google_auto: dict[str, list[str]] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    # 全局自动还承载境外 DNS 和 STUN。不能让上游包装的直连进入自动组。
    candidates = [
        n for n in nodes if n.protocol not in ("direct", "pass", "compatible", "reject", "reject-drop", "dns")
    ]
    if not candidates:
        raise ValueError("自动选择组没有可用的代理节点")
    eligible = {n.name for n in candidates if n.multiplier <= max_auto_multiplier}
    # 仅全局组在全部超出倍率上限时放宽限制，且保留原探测顺序。
    auto_nodes = [n.name for n in candidates if not eligible or n.name in eligible]

    rank = {region: i for i, region in enumerate(TARGET_REGIONS)}
    ordered = sorted(candidates, key=lambda n: (
        rank.get(n.region_group, len(rank)), n.multiplier, n.source_label, n.name,
    ))
    region_nodes: dict[str, list[str]] = {}
    for node in ordered:
        region_nodes.setdefault(node.region_group, []).append(node.name)
    region_auto = {
        region: [name for name in names if name in eligible]
        for region, names in region_nodes.items()
    }
    preferred = None
    if ai_preferred:
        for node in ordered:
            if (node.region_group == "美国" and node.source_id == ai_preferred.get("source")
                    and node.original_name == ai_preferred.get("original")):
                preferred = node.name
                break

    groups: list[dict[str, Any]] = []
    manual_only = set()
    ai_group = None
    google_group = None
    for raw in rules_doc.get("proxy-groups", []):
        if not isinstance(raw, dict):
            continue
        group = copy.deepcopy(raw)
        include = group.pop("include", None)
        options = group.get("proxies", [])
        if include == "all":
            members = [*options, *(n.name for n in ordered)]
        elif include == "auto":
            members = auto_nodes
        elif isinstance(include, str) and include.startswith("auto:"):
            members = region_auto.get(include.split(":", 1)[1], [])
        elif isinstance(include, str) and include.startswith("region:"):
            region = include.split(":", 1)[1]
            if not region_nodes.get(region):
                continue
            if not region_auto[region]:
                manual_only.add(group["name"])
            members = [*options, *region_nodes[region]]
        elif include == "ai":
            # 旧版自定义模板只写 include: ai，未列出美国组。
            members = list(options or ["🇺🇸 美国"])
            if not region_auto.get("美国"):
                members.insert(0, "🚀 节点选择")
            members.extend(region_nodes.get("美国", []))
            # 选中项和显示顺序独立，首选节点仍在美国节点列表的原位置。
            if preferred:
                group["default-selected"] = preferred
            ai_group = group
        elif include == "google":
            google_group = group
            manual_nodes = [
                name for region in ("美国", "日本", "新加坡")
                for name in region_nodes.get(region, [])
            ]
            auto_names = [
                name for region in ("美国", "日本", "新加坡")
                for name in region_auto.get(region, [])
                if name in set((google_auto or {}).get(region, []))
            ]
            members = [*options, *manual_nodes] if (manual_nodes or auto_names) else []
            if not members:
                # Keep the Google rules valid when the published node set has no
                # US/JP/SG candidates at all (for example, a Hong Kong-only profile).
                members = ["🚀 节点选择"]
        elif isinstance(include, str) and include.startswith("google-auto:"):
            region = include.split(":", 1)[1]
            healthy = set((google_auto or {}).get(region, []))
            members = [name for name in region_auto.get(region, []) if name in healthy]
        elif isinstance(include, str) and include.startswith("source:"):
            source = include.split(":", 1)[1]
            members = [n.name for n in nodes if n.source_id == source]
        elif include is not None:
            raise ValueError(f"unknown group include: {include}")
        else:
            members = options
        if members:
            group["proxies"] = list(dict.fromkeys(members))
            groups.append(group)

    # 有低倍率出口时，故障转移不应默认切到只有高倍率节点的地区。
    if eligible and manual_only:
        for group in groups:
            if group.get("type") == "fallback":
                group["proxies"] = [p for p in group["proxies"] if p not in manual_only]

    # Remove references to groups that could not be generated (empty regions, etc.).
    targets = {n.name for n in nodes} | BUILTIN_TARGETS
    while True:
        names = {g.get("name") for g in groups} | targets
        changed = False
        kept: list[dict[str, Any]] = []
        for group in groups:
            proxies = [p for p in group.get("proxies", []) if p in names]
            if proxies != group.get("proxies", []):
                changed = True
            group["proxies"] = proxies
            if not proxies:
                changed = True
                continue
            kept.append(group)
        groups = kept
        if not changed:
            break
    for group in (ai_group, google_group):
        if group and group.get("default-selected") not in group.get("proxies", []):
            group.pop("default-selected", None)
    return groups, ai_group["proxies"] if ai_group else []


def build_profile(nodes: list[Node], rules_doc: dict[str, Any], base: dict[str, Any], ai_preferred: dict[str, str] | None, max_auto_multiplier: float = 1.0, rule_provider_base: str | None = None, google_auto: dict[str, list[str]] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    if not nodes:
        raise ValueError("no nodes to publish")
    groups, ai_members = build_groups(nodes, rules_doc, ai_preferred, max_auto_multiplier, google_auto=google_auto)
    if not groups:
        raise ValueError("no proxy groups generated")
    rules = []
    for rule in rules_doc.get("rules", []):
        if isinstance(rule, str):
            rules.append(rule)
    if not rules:
        raise ValueError("rules.yaml has no rules")
    profile = copy.deepcopy(base)
    profile["proxies"] = [copy.deepcopy(n.proxy) for n in nodes]
    profile["proxy-groups"] = groups
    profile["rules"] = rules
    rule_providers = rules_doc.get("rule-providers")
    if isinstance(rule_providers, dict) and rule_providers:
        copied = copy.deepcopy(rule_providers)
        if rule_provider_base:
            for value in copied.values():
                if isinstance(value, dict) and isinstance(value.get("url"), str):
                    value["url"] = value["url"].replace("{{SIGNALLOFT_RULESET_BASE}}", rule_provider_base.rstrip("/"))
        profile["rule-providers"] = copied
    meta = {
        "nodes": len(nodes),
        "groups": len(groups),
        "ai_members": ai_members,
        "regions": {},
        "sources": {},
    }
    for node in nodes:
        meta["regions"][node.region_group] = meta["regions"].get(node.region_group, 0) + 1
        meta["sources"][node.source_id] = meta["sources"].get(node.source_id, 0) + 1
    return profile, meta


def dump_profile(profile: dict[str, Any], *, legacy: bool = False) -> str:
    options = dict(allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000)
    if not legacy and getattr(yaml, "CSafeDumper", None):
        return yaml.dump(profile, Dumper=yaml.CSafeDumper, **options)
    return yaml.safe_dump(profile, **options)


def _same_yaml(a: Any, b: Any) -> bool:
    # Mapping order matters for DNS policy. Plain equality also accepts True == 1.
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return len(a) == len(b) and all(
            _same_yaml(k, key) and _same_yaml(v, value)
            for (k, v), (key, value) in zip(a.items(), b.items())
        )
    if isinstance(a, list):
        return len(a) == len(b) and all(_same_yaml(x, y) for x, y in zip(a, b))
    return a == b


def _published_text(current: Path, digest: str | None) -> str | None:
    # Preserve the served hash across emitter changes, but never trust an edited file.
    if digest:
        try:
            with current.open("rb") as f:
                raw = f.read(MAX_PROFILE_BYTES + 1)
            if len(raw) <= MAX_PROFILE_BYTES and hashlib.sha256(raw).hexdigest() == digest:
                return raw.decode("utf-8")
        except (OSError, UnicodeError):
            pass
    return None


def profile_candidates(profile: dict[str, Any], current: Path, digest: str | None) -> Iterator[str]:
    """Try unchanged bytes, then LibYAML, then the original emitter. Validate each with Mihomo."""
    tried = set()
    for mode in ("previous", "fast", "legacy"):
        if mode == "fast" and not getattr(yaml, "CSafeDumper", None):
            continue
        legacy = mode == "legacy"
        try:
            text = _published_text(current, digest) if mode == "previous" else dump_profile(profile, legacy=legacy)
            if text is None:
                continue
            raw = text.encode("utf-8")
            if len(raw) > MAX_PROFILE_BYTES:
                if legacy:
                    raise FormatError("聚合超过 Verge 的 4 MiB 限制，请减少所选节点")
                continue
            fingerprint = hashlib.sha256(raw).digest()
            if fingerprint in tried:
                continue
            loader = yaml.SafeLoader if legacy else getattr(yaml, "CSafeLoader", yaml.SafeLoader)
            if not _same_yaml(profile, yaml.load(text, Loader=loader)):
                continue
        except (yaml.YAMLError, ValueError, TypeError, OverflowError, RuntimeError):
            if legacy:
                raise
            continue
        tried.add(fingerprint)
        yield text


def validate_profile_text(text: str, binary: str, data_dir: str | None = None) -> tuple[bool, str]:
    if not binary or not Path(binary).is_file():
        return False, "missing binary"
    tmpdir = None
    try:
        tmpdir = Path(tempfile.mkdtemp(prefix="signalloft-validate-"))
        cfg = tmpdir / "config.yaml"
        cfg.write_text(text, encoding="utf-8")
        directories = [Path(data_dir)] if data_dir else []
        directories.append(Path(binary).parent.parent / "Resources/resources")
        for name in ("geosite.dat", "geoip.dat", "Country.mmdb", "ASN.mmdb"):
            for root in directories:
                if (root / name).is_file():
                    os.symlink((root / name).absolute(), tmpdir / name)
                    break
        if "GEOSITE," in text and not (tmpdir / "geosite.dat").exists():
            return False, "missing geosite.dat"
        if "GEOIP," in text:
            database = "geoip.dat" if re.search(r"(?m)^geodata-mode: true$", text) else "Country.mmdb"
            if not (tmpdir / database).exists():
                return False, "missing geoip data"
        proc = subprocess.run(
            [binary, "-t", "-f", str(cfg), "-d", str(tmpdir)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        # Mihomo can skip malformed classical rules with a warning and exit 0.
        # Check the entire log before truncating it. Never return the rule text.
        if re.search(r"parse classical rule \[.*?\] error:", output, re.IGNORECASE):
            return False, "invalid classical rule"
        if proc.returncode == 0:
            return True, output.strip()[-500:]
        return False, output.strip()[-2000:] or f"exit {proc.returncode}"
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except PermissionError:
        return False, "permission denied"
    except OSError:
        return False, "local error"
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)


class InvalidNode(FormatError):
    """Only the importer can map a published position to a private preview ref."""

    def __init__(self, reason, nodes, index):
        super().__init__(f"聚合中第 {index + 1} 个节点的{reason}，请调整选择。原配置未变")
        self.reason = reason
        self.source_id = nodes[index].source_id
        self.position = sum(n.source_id == self.source_id for n in nodes[:index])


def _core_failure(detail):
    errors = [line for line in detail.lower().splitlines() if "level=error" in line or "level=fatal" in line]
    message = errors[-1].partition("msg=")[2] if errors else ""
    return (message.strip('"') or detail.lower().strip()).removeprefix("parse config error: ")


def _validation_error(detail, nodes):
    # Core output can include URLs, credentials and paths. Match known
    # diagnostics only, never forward the output itself to the UI or logs.
    messages = {
        "missing binary": "未找到 Mihomo，请在首次设置中安装或重新检测 Verge",
        "permission denied": "无法运行 Mihomo 或读取校验文件，请检查应用和目录权限",
        "local error": "无法启动 Mihomo 或创建校验文件，请检查安装和本机存储",
        "timeout": "Mihomo 校验超时，请检查 Verge 地理数据库后重试",
        "": "聚合 YAML 无法无损生成，请检查节点参数和模板",
    }
    reason = messages.get(detail)
    if reason:
        return FormatError(reason + "，原配置未变")
    failure = _core_failure(detail)
    node = re.match(r"proxy (\d{1,6}):", failure)
    if node and (index := int(node[1])) < len(nodes):
        issue = "参数与当前内核不兼容"
        if "unknown method" in failure:
            issue = "加密方式不受支持"
        elif "invalid reality public key" in failure:
            issue = "Reality 公钥无效"
        return InvalidNode(issue, nodes, index)
    category = geosite.missing_category(failure)
    if category:
        reason = f"GeoSite 缺少 {category} 分类，请在 Verge 更新 GeoSite 数据库后重试"
    elif "geosite" in failure:
        reason = "无法加载 GeoSite，请在 Verge 更新 GeoSite 数据库后重试"
    elif "geoip" in failure or "mmdb" in failure:
        reason = "无法加载 GeoIP，请在 Verge 更新 GeoIP 数据库后重试"
    elif match := re.search(r"rules\[(\d{1,6})\]", failure):
        reason = f"Mihomo 无法加载第 {int(match[1]) + 1} 条分流规则，请检查规则模板和内核版本"
    elif "proxy group" in failure or "proxy-group" in failure:
        reason = "Mihomo 无法加载代理组，请检查分组模板和内核版本"
    elif "dns" in failure:
        reason = "Mihomo 无法加载 DNS 配置，请检查基础模板和内核版本"
    else:
        reason = "Mihomo 未通过聚合配置校验，请核对 Verge 版本、节点和模板"
    return FormatError(reason + "，原配置未变")


def validated_text(profile, current, digest, clash, nodes):
    while True:
        detail = ""
        category = None
        for text in profile_candidates(profile, current, digest):
            ok, detail = validate_profile_text(text, clash["binary"], clash.get("data_dir"))
            if ok:
                return text
            if detail in ("timeout", "missing binary", "permission denied", "local error"):
                break
            category = geosite.missing_category(_core_failure(detail))
            if category:
                break
        # Each successful substitution consumes one distinct category. Test
        # the exact bytes to be served against the same installed database.
        if not category or not geosite.inline_category(profile, clash, category):
            raise _validation_error(detail, nodes)


def load_profile_nodes(profile_path: str | Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    with open(profile_path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    proxies = [p for p in data.get("proxies", []) if isinstance(p, dict)]
    by_name = {p.get("name"): p for p in proxies if p.get("name")}
    groups = [g for g in data.get("proxy-groups", []) if isinstance(g, dict)]
    return proxies, by_name, groups
