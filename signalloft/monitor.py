from __future__ import annotations

import concurrent.futures
import contextlib
import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterator

import yaml

from . import build, clash_api, isolated, resources, sources, subscriptions, tg_channel, util, verge
from .config import current_profile_path, load_sources, service_groups
from .regions import region_info
from .state import StateStore

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
)

GEO_SOURCES = [
    ("ipinfo", "https://ipinfo.io/json"),
    ("ipapi", "https://ipapi.co/json/"),
    ("ip-api", "http://ip-api.com/json/?fields=status,country,countryCode,regionName,city,isp,org,as,query"),
    ("ipwho", "https://ipwho.is/"),
]

SERVICES = [
    ("google.com", "https://www.google.com/", {200}, False, False),
    ("google-204", "https://www.google.com/generate_204", {204}, False, False),
    ("gstatic-204", "https://www.gstatic.com/generate_204", {204}, False, False),
    ("google-search", "https://www.google.com/search?q=test&hl=en&gl=us", {200}, True, False),
    ("accounts", "https://accounts.google.com/ServiceLogin", {200}, False, False),
    ("myaccount", "https://myaccount.google.com/", {200, 302}, False, False),
    ("gmail", "https://mail.google.com/", {200, 302}, False, False),
    ("drive", "https://drive.google.com/", {200, 302}, False, False),
    ("youtube", "https://www.youtube.com/", {200}, False, False),
    ("gemini", "https://gemini.google.com/", {200, 302}, False, True),
    ("aistudio", "https://aistudio.google.com/", {200, 302}, False, True),
    ("play", "https://play.google.com/store", {200, 302}, False, False),
    ("maps", "https://maps.google.com/", {200, 302}, False, False),
]

CN_CODES = {"CN", "HK", "MO"}


def _opener(proxy: str | None):
    if proxy:
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    else:
        handler = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(handler)


def fetch(url: str, opener, timeout: int = 20, read_limit: int = 400000) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/json,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(read_limit).decode("utf-8", "ignore")
            return {"status": resp.status, "url": resp.geturl(), "body": body, "error": ""}
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(read_limit).decode("utf-8", "ignore")
        except Exception:
            body = ""
        return {"status": exc.code, "url": url, "body": body, "error": ""}
    except Exception as exc:
        return {"status": 0, "url": url, "body": "", "error": f"{type(exc).__name__}: {exc}"}


def parse_geo(name: str, data: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    if name == "ipinfo":
        return {"ip": data.get("ip", ""), "country": data.get("country", ""), "city": data.get("city", ""), "region": data.get("region", ""), "org": data.get("org", "")}
    if name == "ipapi":
        return {"ip": data.get("ip", ""), "country": data.get("country_code", ""), "city": data.get("city", ""), "region": data.get("region", ""), "org": data.get("org", "")}
    if name == "ip-api":
        return {"ip": data.get("query", ""), "country": data.get("countryCode", ""), "city": data.get("city", ""), "region": data.get("regionName", ""), "org": data.get("org") or data.get("isp") or ""}
    if name == "ipwho":
        conn = data.get("connection") or {}
        return {"ip": data.get("ip", ""), "country": data.get("country_code", ""), "city": data.get("city", ""), "region": data.get("region", ""), "org": conn.get("isp") or conn.get("org") or ""}
    return None


def collect_geo(proxy: str, timeout: int = 20) -> tuple[list[dict[str, Any]], list[str]]:
    opener = _opener(proxy)
    rows, errors = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [(name, pool.submit(fetch, url, opener, timeout)) for name, url in GEO_SOURCES]
    for name, fut in futures:
        res = fut.result()
        if res["status"] != 200 or res["error"]:
            errors.append(f"{name}: {res['error'] or 'HTTP ' + str(res['status'])}")
            continue
        try:
            data = json.loads(res["body"])
        except Exception as exc:
            errors.append(f"{name}: JSON 解析失败 {exc}")
            continue
        row = parse_geo(name, data)
        if row:
            row["source"] = name
            rows.append(row)
        else:
            errors.append(f"{name}: 无法解析")
    return rows, errors


def check_geo(rows: list[dict[str, Any]], errors: list[str], expected_country: str = "") -> list[str]:
    issues: list[str] = []
    if len(rows) < 2:
        issues.append("地理查询成功不足 2 个：" + "; ".join(errors[:4] or ["全部失败"]))
        return issues
    countries: dict[str, list[str]] = {}
    ips: set[str] = set()
    for row in rows:
        cc = (row.get("country") or "").upper()
        countries.setdefault(cc or "??", []).append(row["source"])
        if row.get("ip"):
            ips.add(row["ip"])
    for cc, names in countries.items():
        if cc in CN_CODES:
            issues.append(f"疑似送中：{','.join(names)} 报 {cc}")
        elif expected_country and cc != expected_country:
            issues.append(f"出口地区不符：节点标注 {expected_country}，{','.join(names)} 报 {cc}")
    if len(ips) > 1:
        issues.append("不同来源的出口 IP 不一致：" + ", ".join(sorted(ips)))
    return issues


def _timed_fetch(url, opener, timeout=20):
    start = time.monotonic()
    result = fetch(url, opener, timeout=timeout)
    return {**result, "elapsed": round((time.monotonic() - start) * 1000)}


def check_services(proxy: str, *, service_names: set[str] | None = None,
                   timeout: int = 20) -> tuple[list[str], list[dict[str, Any]]]:
    opener = _opener(proxy)
    issues, results = [], []
    selected = [row for row in SERVICES if service_names is None or row[0] in service_names]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            (name, url, allowed, inspect_search, inspect_region, pool.submit(_timed_fetch, url, opener, timeout))
            for name, url, allowed, inspect_search, inspect_region in selected
        ]
    for name, url, allowed, inspect_search, inspect_region, fut in futures:
        res = fut.result()
        status = res["status"]
        issue_count = len(issues)
        results.append({"name": name, "status": status, "url": res["url"],
                        "elapsed": res["elapsed"], "error": res["error"], "ok": False})
        if res["error"] or status not in allowed:
            issues.append(f"{name}: {res['error'] or 'HTTP ' + str(status)}")
            continue
        host = urllib.parse.urlparse(res["url"]).hostname or ""
        if name in ("google.com", "google-search") and (host.endswith(".cn") or host.endswith(".hk") or host.endswith(".com.hk")):
            issues.append(f"{name}: 被跳转到 {host}（疑似送中）")
        low = res["body"].lower()
        if inspect_search and any(word in low for word in ("unusual traffic", "captcha", "not a robot", "sorry/index")):
            issues.append(f"{name}: 返回了验证码/异常流量页面")
        if inspect_region and any(word in low for word in ("region not supported", "not available in your country", "not supported in your country", "地区不受支持")):
            issues.append(f"{name}: 返回地区不支持页面")
        if inspect_region and "sorry/index" in low:
            issues.append(f"{name}: 返回验证码页")
        results[-1]["ok"] = len(issues) == issue_count
    return issues, results


def run_checks_via(proxy: str, expected_country: str, *, service_names: set[str] | None = None,
                   timeout: int = 20) -> dict[str, Any]:
    rows, geo_errors = collect_geo(proxy, timeout)
    issues = check_geo(rows, geo_errors, expected_country)
    svc_issues, services = check_services(proxy, service_names=service_names, timeout=timeout)
    issues += svc_issues
    return {"ok": not issues, "issues": issues, "geo": rows, "geo_errors": geo_errors, "services": services}


@contextlib.contextmanager
def ephemeral_proxy(node: sources.Node, config: dict) -> Iterator[str]:
    binary = config["clash"]["binary"]
    if not binary or not Path(binary).exists():
        raise RuntimeError(f"找不到 mihomo: {binary}")
    tmpdir = Path(tempfile.mkdtemp(prefix="signalloft-check-"))
    proc: subprocess.Popen | None = None
    try:
        port = isolated.free_port()
        proxy = dict(node.proxy)
        proxy["name"] = "CHECK"
        cfg = {
            "mixed-port": port,
            "allow-lan": False,
            "mode": "rule",
            "log-level": "warning",
            "ipv6": False,
            "dns": {"enable": True, "nameserver": ["223.5.5.5", "119.29.29.29"]},
            "proxies": [proxy],
            "rules": ["MATCH,CHECK"],
        }
        cfg_path = tmpdir / "config.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        data_dir = config["clash"].get("data_dir")
        if data_dir and Path(data_dir).is_dir():
            for name in ("geosite.dat", "geoip.dat", "Country.mmdb", "ASN.mmdb"):
                src = Path(data_dir) / name
                if src.exists():
                    try:
                        os.symlink(src, tmpdir / name)
                    except OSError:
                        pass
        proc = subprocess.Popen(
            [binary, "-f", str(cfg_path), "-d", str(tmpdir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        with resources.tracking(proc, "google"):
            isolated.wait_port(port, proc)
            yield f"http://127.0.0.1:{port}"
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        shutil.rmtree(tmpdir, ignore_errors=True)


def load_registry(store: StateStore, config: dict, *, source_list: list[dict] | None = None) -> dict[str, sources.Node]:
    registry: dict[str, sources.Node] = {}
    for src in (load_sources(config) if source_list is None else source_list):
        cache = store.load_source_cache(src["id"])
        if not cache:
            continue
        for raw in cache.get("nodes", []):
            try:
                node = sources.node_from_dict(raw)
                registry[node.name] = node
            except Exception:
                continue
    if not registry:
        try:
            with current_profile_path(config).open("rb") as fh:
                raw = fh.read(build.MAX_PROFILE_BYTES + 1)
            if len(raw) > build.MAX_PROFILE_BYTES:
                return registry
            data = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) or {}
            for proxy in data.get("proxies", []):
                if not isinstance(proxy, dict) or not proxy.get("name"):
                    continue
                name = proxy["name"]
                registry[name] = sources.Node(
                    name=name, source_id="unknown", source_label="当前配置", region=sources.detect_region(name),
                    region_group="其他", protocol=str(proxy.get("type", "")), original_name=name,
                    multiplier=1.0, proxy=proxy,
                )
        except Exception:
            pass
    return registry


def _clash_get(config: dict, path: str) -> dict[str, Any] | None:
    return clash_api.request(config, path, timeout=5)


def _selected_node(config, store, registry):
    # Follow one coherent controller snapshot. Do not stitch together selections
    # from different groups while the user or automatic selector is switching.
    digest = store.state.get("profile_hash")
    runtime = (_clash_get(config, "/proxies") or {}).get("proxies")
    raw = build._published_text(current_profile_path(config), digest)
    if not raw or not runtime:
        return None
    profile = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    if not verge.runtime_evidence(profile, runtime):
        return None
    groups = {g["name"] for g in profile.get("proxy-groups", [])}
    _, name = service_groups(config["clash"], groups)
    if name not in groups:
        return None
    while name in groups:
        groups.remove(name)
        name = runtime[name].get("now")
    node = registry.get(name)
    if node and any(node.proxy == p for p in profile["proxies"]):
        return node
    return None


def resolve_node(config: dict, store: StateStore) -> tuple[sources.Node, str]:
    registry = load_registry(store, config)
    if not registry:
        raise RuntimeError("没有节点注册表")
    selected = _selected_node(config, store, registry)
    if selected:
        return selected, "clash-api"
    # An unverified fallback is reference-only. AI's preferred node is independent.
    for node in registry.values():
        if node.region_group == "美国":
            return node, "first-us"
    first = next(iter(registry.values()))
    return first, "first-node"


def _summarize(result: dict[str, Any]) -> tuple[str, str]:
    rows = result.get("geo") or []
    ip = ""
    country = ""
    if rows:
        ip = next((r.get("ip") for r in rows if r.get("ip")), "")
        country = next((r.get("country") for r in rows if r.get("country")), "")
    return ip, country


def run_check(config: dict, store: StateStore, dry_run: bool = False) -> dict[str, Any]:
    try:
        version = store.state.get("profile_hash") if store else None
        node, method = resolve_node(config, store)
    except Exception as exc:
        result = {
            "ok": False, "execution_error": True, "issues": [f"无法确定检测节点: {exc}"],
            "node": "", "source": "", "ip": "", "country": "", "services": [], "detail": {},
        }
        if not dry_run:
            _store_check(config, store, result)
        return result
    try:
        expected_country = region_info(node.region)["country"]
        with ephemeral_proxy(node, config) as proxy:
            result = run_checks_via(proxy, expected_country)
            if not result["ok"]:
                time.sleep(float(config.get("monitor", {}).get("retry_delay_seconds", 5)))
                result = run_checks_via(proxy, expected_country)
                result["retried"] = True
    except Exception as exc:
        result = {
            "ok": False, "execution_error": True, "issues": [f"检测执行失败: {exc}"],
            "node": node.name, "source": node.source_label, "ip": "", "country": "",
            "services": [], "detail": {},
        }
        if not dry_run:
            _store_check(config, store, result)
        return result
    result.update({
        "node": node.name,
        "source": node.source_label,
        "method": method,
        "execution_error": False,
    })
    ip, country = _summarize(result)
    result["ip"] = ip
    result["country"] = country
    target = None
    if method == "clash-api":
        try:
            current, origin = resolve_node(config, store)
            if (origin == method and current.name == node.name and current.proxy == node.proxy
                    and store.state.get("profile_hash") == version):
                identity = subscriptions.identity(config, node)
                if identity == subscriptions.identity(config, current):
                    target = identity
        except (OSError, RuntimeError, TypeError, ValueError, KeyError, yaml.YAMLError):
            pass
    if target:
        result["profile_version"] = version
    else:
        result["reference_only"] = True
        result.setdefault("issues", []).append("未确认检测前后为同一组内节点，本次仅供参考")
    if not dry_run:
        _store_check(config, store, result)
        if target:
            _maybe_alert(config, store, result, target=target)
    return result


def _store_check(config: dict, store: StateStore, result: dict[str, Any]) -> None:
    def mutate(state: dict[str, Any]) -> None:
        prev = state.get("check") or {}
        new = dict(result)
        new["last_at"] = util.iso()
        new["alerted"] = bool(prev.get("alerted", False))
        new["last_alert_at"] = prev.get("last_alert_at")
        state["check"] = new
    store.update(mutate)
    store.add_check_history(result)


def _maybe_alert(config: dict, store: StateStore, result: dict[str, Any], prev: dict[str, Any] | None = None,
                 *, target: str = "google") -> None:
    prev = prev or {}
    if result.get("execution_error") or result.get("reference_only"):
        return
    recovery = bool(result.get("ok"))
    # Legacy records contain no endpoint identity. Never assign an old incident
    # to the first node selected after upgrading.
    last_at = (store.state.get("google_incidents") or {}).get(target)
    if target == "google" and prev.get("alerted"):
        last_at = prev.get("last_alert_at")
    active = bool(last_at)
    if recovery and not active:
        return
    message = "✅ Google 检测恢复" if recovery else "🚨 Google 检测异常"
    text = f"{message}\n详细结果请在本机网络诊断页查看\n时间：{util.iso()}"
    if tg_channel.alert(config, "google", target, recovery, text, active, last_at):
        def update(state):
            incidents = state.setdefault("google_incidents", {})
            stamp = util.iso()
            if recovery:
                incidents.pop(target, None)
            else:
                incidents[target] = stamp
            state.setdefault("check", {})["alerted"] = bool(incidents)
            state["check"]["last_alert_at"] = stamp
        store.update(update)


def check_due(config: dict, store: StateStore) -> bool:
    state = store.state
    check = state.get("check") or {}
    last = util.parse_iso(check.get("last_at"))
    if last is None:
        return True
    if util.now() - last >= dt.timedelta(hours=float(config.get("monitor", {}).get("stale_hours", 20))):
        return True
    schedule = str(config.get("monitor", {}).get("schedule", "09:00"))
    try:
        hour, minute = [int(x) for x in schedule.split(":", 1)]
    except ValueError:
        hour, minute = 9, 0
    now = util.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < target:
        return False
    return last.astimezone(util.TZ).date() < now.date()
