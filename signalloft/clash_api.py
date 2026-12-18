from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import stat
import urllib.parse
from typing import Any

from .config import DEFAULT_UNIX_SOCKET

LEGACY_UNIX_SOCKET = "/tmp/verge/verge-mihomo.sock"


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 5):
        super().__init__("localhost", timeout=timeout)
        self.socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)


def _tcp_connection(url: str, timeout: float):
    """Validate a controller origin before passing a bearer token to http.client."""
    if not isinstance(url, str) or re.search(r"[\s\\?#\x00-\x1f\x7f]", url):
        raise ValueError("无效的 Clash 控制器地址")
    api = urllib.parse.urlsplit(url)
    host = api.hostname
    if (not host or api.path not in ("", "/") or api.port == 0
            or not re.fullmatch(r"(?:\[[a-fA-F0-9:.]+\]|[a-zA-Z0-9.-]+)(?::[0-9]+)?", api.netloc)):
        raise ValueError("无效的 Clash 控制器地址")
    if api.scheme == "https":
        return http.client.HTTPSConnection(host, api.port or 443, timeout=timeout)
    if api.scheme == "http" and (host == "localhost" or ipaddress.ip_address(host).is_loopback):
        return http.client.HTTPConnection(host, api.port or 9097, timeout=timeout)
    raise ValueError("Clash 控制器仅支持本机 HTTP 或 HTTPS")


def _connect(clash: dict, timeout: float):
    configured = clash.get("unix_socket")
    if configured:
        for path in dict.fromkeys((configured, DEFAULT_UNIX_SOCKET, LEGACY_UNIX_SOCKET)):
            try:
                info = os.stat(path, follow_symlinks=path == configured)
            except OSError:
                continue
            if not stat.S_ISSOCK(info.st_mode):
                continue
            if path != configured and info.st_uid not in (0, os.getuid()):
                continue
            conn = UnixHTTPConnection(path, timeout)
            try:
                conn.connect()
            except OSError:
                conn.close()
                continue
            return conn, (info.st_dev, info.st_ino)

    return _tcp_connection(clash.get("api", "http://127.0.0.1:9097"), timeout), "tcp"


def request(config: dict, path: str, method: str = "GET", body: bytes | None = None, timeout: float = 5) -> dict[str, Any] | None:
    return request_with_session(config, path, method, body, timeout)[0]


def request_with_session(config: dict, path: str, method: str = "GET", body: bytes | None = None,
                         timeout: float = 5) -> tuple[dict[str, Any] | None, tuple[int, int] | str | None]:
    """Identify the controller that supplied the counters, even after socket fallback."""
    clash = config.get("clash", {})
    headers = {"Authorization": f"Bearer {clash.get('secret', '')}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    conn = None
    try:
        conn, session = _connect(clash, timeout)
        # Never forward a configured controller secret to an auto-discovered socket.
        if isinstance(conn, UnixHTTPConnection) and conn.socket_path != clash["unix_socket"]:
            headers.pop("Authorization")
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        if resp.status >= 400:
            return None, None
        return json.loads(data.decode("utf-8")), session
    except Exception:
        return None, None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
