"""Observe a single published proxy in isolation without changing any Clash selection."""
from __future__ import annotations

import contextlib
import http.client
import subprocess
from concurrent.futures import ThreadPoolExecutor

import yaml

from . import clash_api, ip_services, ip_sources, isolated, network, util, verge
from .config import mixed_port

ECHOES = (("api.ipify.org", "/"), ("api-ipv4.ip.sb", "/ip"))
PROTOCOLS = {"vless", "vmess", "ss", "ssr", "trojan", "hysteria", "hysteria2", "tuic",
             "http", "socks5", "snell", "anytls", "wireguard", "mieru"}


class ProbeError(Exception):
    pass


def resolve(config, ref, *, live=True):
    profile = network._profile(config)
    raw = next((p for token, p in network.published_nodes(profile) if token == ref), None)
    if not raw:
        raise ProbeError("节点配置已变化，请刷新列表后重测")
    name = raw["name"]
    if (not name or name.upper() in ("DIRECT", "REJECT", "GLOBAL", "PASS")
            or raw.get("type") not in PROTOCOLS or not raw.get("server")
            or raw.get("dialer-proxy") or raw.get("interface-name") or raw.get("routing-mark")):
        raise ProbeError("此节点不能独立运行，已停止检测")
    if live:
        runtime = (clash_api.request(config, "/proxies", timeout=2) or {}).get("proxies")
        if name not in verge.runtime_nodes(profile, runtime):
            raise ProbeError("节点未载入或版本与当前订阅不符，请刷新 Clash 后再试")
    return raw


def _isolated(config, raw, services=()):
    hosts = dict.fromkeys(host for host, _ in ECHOES)
    hosts["api.ip.sb"] = None
    hosts.update(dict.fromkeys(ip_services.TARGETS[k][0] for k in services))
    return isolated.session(config, raw, [f"DOMAIN,{host},CHECK" for host in hosts], "ip")


def _echo(target, port, auth):
    host, path = target
    try:
        ip = ip_sources.request(host, path, port=port, auth=auth, plain=True)
        if ":" in ip:
            raise ValueError
        return {"host": host, "ip": ip, "state": "ok"}
    except ip_sources.Unavailable as exc:
        return {"host": host, **exc.result()}
    except (OSError, ValueError, http.client.HTTPException):
        return {"host": host, "state": "failed"}


def observe(config, ref, services=()):
    try:
        raw = resolve(config, ref) if ref else None
        if raw:
            route = _isolated(config, raw, services)
        else:
            port = mixed_port(config)
            if port is None:
                raise ProbeError("请检查 clash.mixed_port 端口配置")
            route = contextlib.nullcontext((port, ""))
        with route as (port, auth), ThreadPoolExecutor(max_workers=2) as pool:
            def echoes():
                return list(pool.map(lambda target: _echo(target, port, auth), ECHOES))

            before = echoes()
            data = {"node_ref": ref, "observed_at": util.iso(), "echoes": before}
            if services and raw and any(x.get("ip") for x in before):
                data["checks"] = ip_services.inspect(config, services, port, auth)
                after = echoes()
                data["after"] = after
                addresses = {x["ip"] for x in before + after if "ip" in x}
                data["binding"] = ("multiple" if len(addresses) != 1 else
                                   "stable" if any(x.get("ip") for x in after) else "unconfirmed")
        if ref:
            resolve(config, ref)
    except (RuntimeError, subprocess.SubprocessError, OSError, ValueError, yaml.YAMLError,
            http.client.HTTPException):
        raise ProbeError("无法启动临时检测，请检查临时目录和 Mihomo") from None
    return data
