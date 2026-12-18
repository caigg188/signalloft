"""HTTPS entry checks through the active local Clash routing policy."""
from __future__ import annotations

import email.utils
import http.client
import math
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from . import clash_api, util
from .config import mixed_port

BUDGET = 6
READ_LIMIT = 16 * 1024


@dataclass(frozen=True)
class Site:
    label: str
    group: str
    host: str
    quick: bool = False
    path: str = "/"

    @property
    def url(self):
        return f"https://{self.host}{self.path}"


SITES = {
    "baidu": Site("百度", "中国大陆", "www.baidu.com", True),
    "qq": Site("腾讯网", "中国大陆", "www.qq.com"),
    "bili": Site("哔哩哔哩", "中国大陆", "www.bilibili.com"),
    "deepseek": Site("DeepSeek", "国内 AI", "chat.deepseek.com", True),
    "kimi": Site("Kimi", "国内 AI", "www.kimi.com"),
    "qw": Site("千问", "国内 AI", "www.qianwen.com"),
    "gpt": Site("ChatGPT", "海外 AI", "chatgpt.com", True),
    "claude": Site("Claude", "海外 AI", "claude.ai"),
    "gemini": Site("Gemini", "海外 AI", "gemini.google.com"),
    "tg": Site("Telegram Web", "通讯与社交", "web.telegram.org", True),
    "discord": Site("Discord", "通讯与社交", "discord.com"),
    "x": Site("X", "通讯与社交", "x.com"),
    "yt": Site("YouTube", "流媒体", "www.youtube.com", True),
    "netflix": Site("Netflix", "流媒体", "www.netflix.com"),
    "spotify": Site("Spotify", "流媒体", "open.spotify.com"),
    "google": Site("Google 204", "基础与开发", "www.google.com", path="/generate_204"),
    "cf": Site("Cloudflare 204", "基础与开发", "cp.cloudflare.com", True, "/generate_204"),
    "git": Site("GitHub", "基础与开发", "github.com"),
}


def catalog():
    return [{"id": key, "name": site.label, "group": site.group, "host": site.host,
             "quick": site.quick} for key, site in SITES.items()]


def _matches(meta, source, host, inbound):
    address, port = source
    target = meta.get("host") or meta.get("sniffHost")
    return (meta.get("sourceIP") == address and str(meta.get("sourcePort")) == str(port)
            and str(meta.get("destinationPort")) == "443"
            and str(meta.get("inboundPort") or inbound) == str(inbound)
            and isinstance(target, str) and target.lower().rstrip(".") == host)


def _route(config, source, host, timeout):
    inbound = mixed_port(config)
    if inbound is None:
        return None
    data = clash_api.request(config, "/connections", timeout=timeout)
    # A group selection or another client's connection to the same site is not evidence.
    if not isinstance(data, dict) or not isinstance(data.get("connections"), list):
        return None
    matches = [row for row in data["connections"]
               if isinstance(row, dict) and isinstance(row.get("metadata"), dict)
               and _matches(row["metadata"], source, host, inbound)]
    if len(matches) != 1:
        return None
    row = matches[0]
    chain = row.get("chains")
    if not isinstance(chain, list) or not 1 <= len(chain) <= 32 or not all(
        isinstance(s, str) and s.isprintable() and 0 < len(s) <= 200 for s in chain
    ):
        return None
    rule, payload = row.get("rule") or "", row.get("rulePayload") or ""
    label = rule if isinstance(rule, str) and re.fullmatch(r"[A-Za-z0-9-]{1,32}", rule) else ""
    if (label.lower() in {"ruleset", "geosite", "domain", "domainsuffix", "geoip"}
            and isinstance(payload, str) and re.fullmatch(r"[\w.!-]{1,80}", payload)):
        label += " · " + payload
    return {"chain": list(reversed(chain)), "rule": label}


def _retry_seconds(value):
    value = (value or "").strip()
    if re.fullmatch(r"[0-9]{1,9}", value):
        return int(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
        if when.tzinfo:
            return max(0, math.ceil(when.timestamp() - time.time()))
    except (ValueError, OSError, TypeError, OverflowError):
        pass
    return 60


def _redirect(site, location):
    try:
        url = urlsplit(urljoin(site.url, location))
        if url.scheme != "https" or url.username is not None or url.port not in (None, 443):
            return "redirect"
    except ValueError:
        return "redirect"
    if url.hostname == site.host and re.match(r"^/(?:login|signin|auth/login|i/flow/login)(?:/|$)", url.path):
        return "login"
    if (site.host in {"gemini.google.com", "www.youtube.com"} and url.hostname == "accounts.google.com"
            and url.path.startswith(("/ServiceLogin", "/v3/signin", "/signin"))):
        return "login"
    return "redirect"


def _status(site, response):
    code = response.status
    if response.getheader("cf-mitigated") == "challenge":
        return "challenge"
    if code == 429:
        return "limited"
    if code == 401:
        return "login"
    if code == 403:
        return "denied"
    if 300 <= code < 400:
        return _redirect(site, response.getheader("Location") or "")
    if code >= 500:
        return "server"
    if site.path == "/generate_204":
        return "normal" if code == 204 else "unexpected"
    if code != 200:
        return "unexpected"
    # Inspect only a bounded prefix. Never return the body, cookies or redirect URL.
    prefix = response.read(READ_LIMIT).decode("utf-8", "ignore").lower()
    if re.search(r"<title[^>]*>\s*(?:just a moment\.\.\.|captcha|security verification|安全验证)\s*</title>", prefix):
        return "challenge"
    if re.search(r"<(?:title|h1)\b[^>]*>[^<]{0,120}(?:region not supported|not (?:available|supported) "
                 r"in your (?:country|region)|地区不受支持|所在地区暂不支持)", prefix):
        return "region"
    if not re.search(r"<(?:!doctype html|html|head|body)\b", prefix):
        return "unexpected"
    return "normal"


class _Tunnel(http.client.HTTPSConnection):
    """Bound the whole exchange, including slow streams that defeat per-read timeouts."""

    guard = timer = None
    stage = "proxy"

    def _tunnel(self):
        # Keep a reference across TLS wrapping and HTTPResponse taking socket ownership.
        self.guard = self.sock.dup()
        self.set_deadline(self.deadline)
        self.stage = "connect"
        super()._tunnel()
        self.stage = "tls"

    def set_deadline(self, deadline):
        """Allow a shorter connect budget without limiting the subsequent response."""
        if self.timer:
            self.timer.cancel()
            self.timer.join()
        self.deadline = deadline
        self.timer = threading.Timer(max(0, deadline - time.monotonic()), self._interrupt)
        self.timer.daemon = True
        self.timer.start()

    def _interrupt(self):
        try:
            self.guard.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def finish(self):
        if self.timer:
            self.timer.cancel()
        if self.guard:
            self.guard.close()
        self.close()


def check(config, key):
    return check_site(config, SITES[key])


def check_site(config, site):
    start = time.monotonic()
    port = mixed_port(config)
    if port is None:
        return {"ok": True, "available": False, "state": "proxy", "status": None, "stage": "proxy",
                "elapsed": None, "route": None, "checked_at": util.iso(), "retry_after": 0}
    conn = _Tunnel("127.0.0.1", port, timeout=BUDGET)
    conn.deadline = start + BUDGET
    status = route = elapsed = None
    retry = 0
    try:
        conn.set_tunnel(site.host, 443)
        conn.connect()
        # The handshake has established the path and the connection is still live.
        conn.stage = "headers"
        sampled = time.monotonic()
        if sampled < conn.deadline:
            route = _route(config, conn.sock.getsockname(), site.host, min(.4, conn.deadline - sampled))
        overhead = time.monotonic() - sampled
        if time.monotonic() >= conn.deadline:
            raise TimeoutError
        conn.request("GET", site.path, headers={"Accept": "text/html,*/*;q=0.8",
                                               "User-Agent": "SignalLoft/1.0 (connectivity check)",
                                               "Accept-Encoding": "identity"})
        with conn.getresponse() as response:
            status = response.status
            elapsed = round(1000 * (time.monotonic() - start - overhead))
            conn.stage = "body"
            if status == 429:
                retry = _retry_seconds(response.getheader("Retry-After"))
            state = _status(site, response)
    except TimeoutError:
        state = "timeout"
    except ssl.SSLError:
        state = "tls"
    except (http.client.HTTPException, OSError, UnicodeError):
        state = conn.stage if conn.stage in ("proxy", "connect", "tls") else "transport"
    finally:
        conn.finish()
    if time.monotonic() >= conn.deadline:
        state = "timeout"
    return {"ok": True, "available": state == "normal", "state": state, "status": status,
            "stage": conn.stage, "elapsed": elapsed, "route": route, "checked_at": util.iso(),
            "retry_after": retry}
