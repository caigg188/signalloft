"""Offline input adapters. Only node data, never provider files or upstream rules."""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import re
import uuid
from urllib.parse import parse_qsl, quote, unquote, urlsplit

import yaml

MAX_ROWS = 5000
TYPES = {"ss", "ssr", "trojan", "vmess", "vless", "anytls", "hysteria2", "tuic", "socks5", "http"}
ALIASES = {"hy2": "hysteria2", "socks": "socks5"}
FORBIDDEN = {
    "proxy-providers",
    "dialer-proxy",
    "interface-name",
    "routing-mark",
    "certificate",
    "private-key",
    "ca",
    "ca-str",
    "client-certificate",
    "client-key",
    "path-file",
    "ip-version-file",
    "ech-opts",
    "script",
    "listeners",
    "provider",
    "include-all",
    "proxy-groups",
    "rules",
    "dns",
    "external-controller",
    "plugin-path",
    "proxy",
}
BOOL_KEYS = {
    "udp",
    "tls",
    "tfo",
    "mptcp",
    "skip-cert-verify",
    "disable-sni",
    "reduce-rtt",
    "udp-over-tcp",
    "allow-insecure",
    "enabled",
    "packet-addr",
    "xudp",
    "fast-open",
    "v2ray-http-upgrade",
    "v2ray-http-upgrade-fast-open",
    "global-padding",
    "authenticated-length",
    "no-grpc-header",
    "x-padding-obfs-mode",
    "strict",
    "padding",
    "client-fingerprint-random",
}


class FormatError(ValueError):
    """A fixed, non-secret error suitable for displaying in the local UI."""


class NodeLoader(yaml.BaseLoader):
    # Preserve strings such as short-id: 001234, passwords and names like "ON".
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise FormatError("不支持 YAML 别名，请粘贴独立的节点列表")
        self.depth = getattr(self, "depth", 0) + 1
        self.total = getattr(self, "total", 0) + 1
        if self.depth > 15 or self.total > 300000:
            raise FormatError("节点数据层级或体积超限")
        node = super().compose_node(parent, index)
        self.depth -= 1
        return node

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise FormatError("YAML 含重复字段")
        return result


def decode(value: str) -> str:
    value = re.sub(r"\s+", "", value)
    try:
        return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True).decode("utf-8-sig")
    except (ValueError, binascii.Error):
        raise FormatError("Base64 内容无效") from None


def boolean(value) -> bool:
    if str(value).lower() in ("true", "1", "yes", "on"):
        return True
    if str(value).lower() in ("false", "0", "no", "off", ""):
        return False
    raise FormatError("布尔参数无效")


def _fields(value, key="", parent=""):
    if isinstance(value, list):
        return [_fields(item) for item in value]
    if isinstance(value, dict):
        if any(not isinstance(k, str) or k.lower().replace("_", "-") in FORBIDDEN for k in value):
            raise FormatError("含有本地文件、额外拨号或非节点设置")
        for k, v in value.items():
            normalized = k.lower().replace("_", "-")
            if normalized.replace("-", "") in ("skipcertverify", "allowinsecure", "insecure") and boolean(v):
                raise FormatError("要求跳过证书校验")
            if normalized in ("tls", "udp", "skip-cert-verify", "allow-insecure") and normalized != k:
                raise FormatError("节点开关键名无效")
        return {k: _fields(v, k, key) for k, v in value.items()}
    if key in BOOL_KEYS:
        return boolean(value)
    # XHTTP reuse-settings.max-connections accepts ranges such as "2-4".
    if key == "max-connections" and parent != "reuse-settings":
        return int(value)
    if key in (
        "port",
        "alterId",
        "max-early-data",
        "heartbeat-interval",
        "idle-session-check-interval",
        "idle-session-timeout",
        "min-idle-session",
        "max-streams",
        "max-receive-buffer-per-stream",
        "h-keep-alive-period",
    ):
        return int(value)
    if not isinstance(value, str) or len(value) > 16384 or "\0" in value or re.search(r"[\ud800-\udfff]", value):
        raise FormatError("节点参数无效")
    return value


def validate_node(raw, pos):
    if not isinstance(raw, dict):
        raise FormatError("不是节点条目")
    node = _fields(raw)
    proto = node.get("type", "").lower()
    proto = node["type"] = ALIASES.get(proto, proto)
    if proto not in TYPES:
        raise FormatError("暂不支持该协议")
    if not isinstance(node.get("server"), str) or not node["server"].strip():
        raise FormatError("缺少服务器")
    server = node["server"].strip().strip("[]")
    if re.search(r"[\s/@?#\\]", server) or server.lower().rstrip(".").endswith(("localhost", ".local")):
        raise FormatError("无效的服务器地址")
    try:
        ip = ipaddress.ip_address(server)
    except ValueError:
        if ":" in server or not re.fullmatch(r"[\w.-]+", server):
            raise FormatError("无效的服务器地址")
    else:
        if not ip.is_global or ip.is_multicast:
            raise FormatError("不导入本地或保留地址")
    node["server"] = server
    if not 0 < node.get("port", 0) <= 65535:
        raise FormatError("缺少有效端口")
    if node.get("network") == "xhttp":
        if proto != "vless":
            raise FormatError("XHTTP 仅适用于 VLESS")
        opts = node.get("xhttp-opts", {})
        if not isinstance(opts, dict) or opts.get("mode", "auto") not in ("auto", "stream-one", "stream-up", "packet-up"):
            raise FormatError("XHTTP 参数无效")
        download = opts.get("download-settings", {})
        if (
            not isinstance(download, dict) or download.get("server", server) != server
            or download.get("port", node["port"]) != node["port"]
        ):
            raise FormatError("不支持 XHTTP 额外下载地址")
    elif node.get("network") not in (None, "tcp", "ws", "grpc", "h2", "http", "httpupgrade"):
        raise FormatError("暂不支持该传输方式")
    if proto == "vless" and node.get("encryption", "none") not in ("", "none"):
        # Preserve opaque key material. Mihomo validates the full expression at publication.
        if not re.fullmatch(r"mlkem768x25519plus\.(native|xorpub|random)\.[01]rtt\.\S+", node["encryption"]):
            raise FormatError("暂不支持此 VLESS 加密方式")
    if node.get("plugin") not in (None, "obfs", "v2ray-plugin", "shadow-tls", "restls"):
        raise FormatError("不支持该插件")
    if proto in ("ss", "ssr", "trojan", "hysteria2", "anytls") and not node.get("password"):
        raise FormatError("缺少密码")
    if proto in ("ss", "ssr") and not node.get("cipher"):
        raise FormatError("缺少加密方式")
    if proto in ("vmess", "vless", "tuic"):
        if proto == "tuic" and not node.get("token") and not node.get("password"):
            raise FormatError("缺少 TUIC 凭据")
        if proto != "tuic" or not node.get("token"):
            try:
                node["uuid"] = str(uuid.UUID(node.get("uuid", "")))
            except (TypeError, ValueError, AttributeError):
                raise FormatError("UUID 无效") from None
    name = node.get("name") or f"{proto.upper()} {pos:02d}"
    if (
        not isinstance(name, str)
        or len(name) > 160
        or re.search(r"[\x00-\x1f]|://|@|(?:token|password)=", name, re.I)
        or any(
            isinstance(node.get(k), str) and len(node[k]) >= 6 and node[k] in name
            for k in ("password", "token", "uuid", "username", "encryption")
        )
    ):
        name = f"{proto.upper()} {pos:02d}"
    node["name"] = name.strip() or f"{proto.upper()} {pos:02d}"
    return node


def _security(params, default):
    security = params.get("security")
    if security is not None and security not in ("none", "tls", "reality"):
        raise FormatError("不支持该安全层")
    if "tls" in params:
        alias = str(params["tls"]).lower()
        if alias not in ("none", "tls", "reality"):
            alias = "tls" if boolean(alias) else "none"
        if security and security != alias:
            raise FormatError("链接中的 TLS 设置冲突")
        security = alias
    return security or default


def _transport(node, params):
    proto = node["type"]
    security = _security(params, "tls" if proto == "trojan" else "none")
    if proto in ("vmess", "vless"):
        node["tls"] = security != "none"
    if proto == "trojan" and security != "tls":
        raise FormatError("Trojan 需要 TLS")
    if security == "reality" and proto != "vless":
        raise FormatError("暂不支持此 Reality 组合")
    if security != "reality" and (params.get("pbk") or params.get("sid")):
        raise FormatError("Reality 参数与安全层不匹配")
    if security == "reality":
        if not params.get("pbk"):
            raise FormatError("缺少 Reality 公钥")
        node["reality-opts"] = {"public-key": params["pbk"], "short-id": params.get("sid", "")}
    net = params.get("type") or "tcp"
    if params.get("headerType", "none") not in ("none", ""):
        raise FormatError("暂不支持该传输伪装方式")
    if net != "grpc" and (params.get("authority") or params.get("serviceName") or params.get("mode")):
        raise FormatError("传输参数与节点网络不匹配")
    if net in ("ws", "httpupgrade"):
        node["network"] = "ws"
        opts = node["ws-opts"] = {"path": params.get("path") or "/"}
        if params.get("host"):
            opts["headers"] = {"Host": params["host"]}
        if net == "httpupgrade":
            opts["v2ray-http-upgrade"] = True
    elif net == "grpc":
        if params.get("authority") or params.get("mode") not in (None, "", "gun"):
            raise FormatError("暂不支持此 gRPC Authority 或传输模式")
        node["network"] = net
        node["grpc-opts"] = {"grpc-service-name": params.get("serviceName") or params.get("path", "")}
    elif net in ("h2", "http"):
        node["network"] = net
        hosts = params.get("host", "").split(",")
        path = params.get("path") or "/"
        node[net + "-opts"] = (
            {"host": hosts, "path": path} if net == "h2" else {"headers": {"Host": hosts}, "path": [path]}
        )
    elif net not in ("tcp", "raw"):
        raise FormatError("暂不支持该传输方式")
    if params.get("flow"):
        node["flow"] = params["flow"]


def _ssr(value):
    main, _, extra = decode(value).partition("/?")
    host, port, protocol, cipher, obfs, password = main.rsplit(":", 5)
    params = dict(parse_qsl(extra))
    return {
        "type": "ssr",
        "server": host,
        "port": port,
        "cipher": cipher,
        "password": decode(password),
        "protocol": protocol,
        "obfs": obfs,
        "obfs-param": decode(params.get("obfsparam", "")),
        "protocol-param": decode(params.get("protoparam", "")),
        "name": decode(params.get("remarks", "")),
    }


_PARAMETER_NAMES = {
    "servername": "sni", "peer": "sni",
    "net": "type", "network": "type", "transport": "type", "servicename": "serviceName",
    "headertype": "headerType", "clientfingerprint": "fp",
    "publickey": "pbk", "shortid": "sid",
    "congestioncontrol": "congestion-controller", "congestioncontroller": "congestion-controller",
    "udprelaymode": "udp-relay-mode", "disablesni": "disable-sni", "reducertt": "reduce-rtt",
    "obfspassword": "obfs-password",
}
_UNSUPPORTED = {
    "ech", "echconfig", "mport", "ports", "pinsha256", "pinnedpeercertsha256",
    "pinnedpeercertchainsha256", "pbk2", "packetencoding", "allowinsecureifpinned",
    "auth", "username", "password", "token", "uuid", "privatekey", "certificate",
}
_TUIC_FIELDS = ("congestion-controller", "udp-relay-mode", "disable-sni", "reduce-rtt")


def _query(query, proto):
    params = {}
    for raw, value in parse_qsl(query, max_num_fields=100, keep_blank_values=True, errors="strict"):
        key = raw.lower().replace("_", "").replace("-", "")
        if not value:
            if key in ("tls", "security"):
                raise FormatError("链接中的 TLS 设置为空")
            continue
        if key in _UNSUPPORTED or (key == "spx" and value != "/"):
            raise FormatError("链接包含尚不支持的传输或证书参数")
        name = _PARAMETER_NAMES.get(key, key)
        if (
            (name in _TUIC_FIELDS and proto != "tuic")
            or (name in ("pbk", "sid", "flow") and proto != "vless")
            or (name in ("obfs", "obfs-password") and proto != "hysteria2")
            or (name == "plugin" and proto != "ss")
            or (name == "encryption" and proto not in ("vmess", "vless"))
            or (name in ("type", "serviceName", "authority", "mode", "headerType")
                and proto not in ("vmess", "vless", "trojan"))
        ):
            raise FormatError("链接参数与节点协议不匹配")
        if name in params:
            raise FormatError("链接含重复参数")
        params[name] = value
    return params


def _uri(line: str) -> dict:
    scheme, sep, rest = line.partition("://")
    proto = ALIASES.get(scheme.lower(), scheme.lower())
    if not sep or proto not in TYPES or proto == "http":
        raise FormatError("不支持的代理链接")
    if proto == "ssr":
        return _ssr(rest)
    if proto == "vmess" and "@" not in rest:
        data = json.loads(decode(rest.split("#")[0]))
        if not isinstance(data, dict) or data.get("type", "none") not in ("none", ""):
            raise FormatError("VMess 配置或伪装类型无效")
        node = {
            "type": proto,
            "name": data.get("ps"),
            "server": data["add"],
            "port": data["port"],
            "uuid": data["id"],
            "cipher": data.get("scy") or "auto",
            "alterId": data.get("aid") or 0,
        }
        params = {**data, "type": data.get("net")}
        node["name"] = node["name"] or ""
    else:
        if proto == "ss" and "@" not in rest.split("#")[0]:
            raw, _, label = rest.partition("#")
            # Whole-link Base64 stores literal credentials, not URL escapes.
            userinfo, endpoint = decode(raw).rsplit("@", 1)
            line = "ss://" + quote(userinfo, safe=":") + "@" + endpoint + "#" + label
        u = urlsplit(line)
        params = _query(u.query, proto)
        if u.path not in ("", "/"):
            raise FormatError("链接路径需通过传输参数提供")
        user = unquote(u.username or "", errors="strict")
        password = unquote(u.password or "", errors="strict")
        node = {"name": unquote(u.fragment), "type": proto, "server": u.hostname or "", "port": u.port or 0}
        if proto == "ss":
            if not u.password:
                user, password = decode(user).split(":", 1)
            node.update(cipher=user, password=password)
            if params.get("plugin"):
                plugin, *options = params["plugin"].split(";")
                node["plugin"] = {"obfs-local": "obfs"}.get(plugin, plugin)
                opts = node["plugin-opts"] = {}
                for opt in filter(None, options):
                    key, eq, val = opt.partition("=")
                    opts[{"obfs": "mode", "obfs-host": "host"}.get(key, key)] = val if eq else "true"
        elif proto in ("vless", "vmess"):
            node["uuid"] = user
            if proto == "vmess":
                node.update(cipher=params.get("encryption", "auto"), alterId=0)
            elif params.get("encryption", "none") != "none":
                node["encryption"] = params["encryption"]
        elif proto in ("tuic", "socks5"):
            if proto == "tuic" and not password:
                node["token"] = user
            else:
                node["uuid" if proto == "tuic" else "username"] = user
                node["password"] = password
        else:
            node["password"] = user + (":" + password if password else "")
        if proto == "hysteria2" and params.get("obfs"):
            node["obfs"] = params["obfs"]
            node["obfs-password"] = params.get("obfs-password", "")
        if proto == "tuic":
            for k in _TUIC_FIELDS:
                if params.get(k):
                    node[k] = params[k]
    if any(
        boolean(v)
        for k, v in params.items()
        if k.lower().replace("_", "").replace("-", "") in ("allowinsecure", "insecure", "skipcertverify")
    ):
        raise FormatError("要求跳过证书校验")
    if proto in ("vmess", "vless", "trojan"):
        _transport(node, params)
    elif proto == "socks5":
        if "tls" in params or "security" in params:
            security = _security(params, "none")
            if security not in ("tls", "none"):
                raise FormatError("SOCKS5 安全层无效")
            node["tls"] = security == "tls"
        if params.get("sni", node["server"]) != node["server"] or params.get("alpn") or params.get("fp"):
            raise FormatError("暂不支持此 SOCKS5 握手参数")
    else:
        required = "none" if proto == "ss" else "tls"
        if _security(params, required) != required:
            raise FormatError("安全层与节点协议不匹配")
    if params.get("sni") or params.get("peer"):
        node["servername" if proto in ("vmess", "vless") else "sni"] = params.get("sni") or params["peer"]
    if params.get("fp"):
        node["client-fingerprint"] = params["fp"]
    if params.get("alpn"):
        node["alpn"] = params["alpn"].split(",") if isinstance(params["alpn"], str) else params["alpn"]
    node["udp"] = boolean(params.get("udp", True))
    return node


def _node_section(text):
    """Scan root keys without constructing rules, providers or YAML aliases."""
    stream = yaml.parse(text, Loader=getattr(yaml, "CBaseLoader", yaml.BaseLoader))
    next(stream)  # StreamStart
    if not isinstance(next(stream), yaml.DocumentStartEvent) or not isinstance(next(stream), yaml.MappingStartEvent):
        return text
    section = None
    for key in stream:
        if isinstance(key, yaml.MappingEndEvent):
            break
        if not isinstance(key, yaml.ScalarEvent):
            raise FormatError("YAML 顶层字段无效")
        start = end = next(stream)
        depth = int(isinstance(start, yaml.CollectionStartEvent))
        while depth:
            end = next(stream)
            if isinstance(end, yaml.CollectionStartEvent):
                depth += 1
            elif isinstance(end, yaml.CollectionEndEvent):
                depth -= 1
        if key.value == "proxies":
            if section is not None:
                raise FormatError("YAML 含重复节点列表")
            if not isinstance(start, yaml.SequenceStartEvent):
                raise FormatError("proxies 必须是独立节点列表")
            # Keep the original indentation of a block sequence's first item.
            indent = "" if start.flow_style else " " * start.start_mark.column
            section = indent + text[start.start_mark.index:end.end_mark.index]
    if any(isinstance(event, yaml.DocumentStartEvent) for event in stream):
        raise FormatError("一次只能导入一份 YAML 文档")
    return section if section is not None else text


def _split(body: str, outer=True):
    body = body.lstrip("\ufeff")
    value = body.strip()
    if not value:
        raise FormatError("订阅内容为空")
    if value.startswith("<"):
        raise FormatError("链接返回了网页，请复制服务商的订阅地址")
    if re.search(
        r"""(?m)^[ \t]*(?:[\[{]|-(?:\s|--)|%YAML|["']?(?:proxies|type|server|name|proxy-providers)["']?[ \t]*:)""",
        value,
    ):
        try:
            parsed = yaml.load(_node_section(body), Loader=NodeLoader)
        except (yaml.YAMLError, StopIteration):
            raise FormatError("Clash YAML 格式无效") from None
        rows = parsed.get("proxies", [parsed] if "type" in parsed else []) if isinstance(parsed, dict) else parsed
        if not isinstance(rows, list) or not rows:
            raise FormatError("未找到节点列表，不展开外部 provider")
        return "Clash YAML", rows
    if "://" in value:
        return "代理 URI", [
            line.strip() for line in value.splitlines() if line.strip() and not line.lstrip().startswith("#")
        ]
    if outer:
        _, rows = _split(decode(value), False)
        return "V2Ray · Base64", rows
    raise FormatError("未识别订阅格式，请粘贴 YAML 或节点链接")


def connection_parameters(node):
    """Match the same connection in the preview and in saved selection policies."""
    proxy = {k: v for k, v in node.items() if k != "name"}
    proxy["server"] = proxy["server"].lower().rstrip(".")
    return proxy


def parse(body: str, *, node_names=None) -> tuple[str, list, list]:
    if not isinstance(body, str) or len(body.encode("utf-8")) > 20 * 1024 * 1024:
        raise FormatError("内容超过 20 MiB")
    fmt, rows = _split(body)
    if len(rows) > MAX_ROWS:
        raise FormatError("单次最多处理 5000 条节点")
    nodes, skipped, seen = [], [], set()
    for pos, item in enumerate(rows, 1):
        try:
            raw = _uri(item) if isinstance(item, str) else item
            if node_names is not None and isinstance(raw, dict):
                node_names.append(raw.get("name"))
            node = validate_node(raw, pos)
            key = json.dumps(connection_parameters(node), sort_keys=True)
            if key in seen:
                raise FormatError("重复节点")
            seen.add(key)
            nodes.append(node)
        except FormatError as exc:
            skipped.append({"row": pos, "reason": str(exc)})
        except (ValueError, KeyError, IndexError, AttributeError, TypeError, OverflowError, RecursionError):
            skipped.append({"row": pos, "reason": "协议参数或编码无效"})
    if not nodes:
        reason = skipped[0]["reason"] if skipped else "未找到节点"
        raise FormatError(f"没有可导入的节点，{reason}")
    return fmt, nodes, skipped
