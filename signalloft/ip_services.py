"""Fixed, read-only public entry checks. No account, model inference or media playback."""
from __future__ import annotations

import http.client
import re
import ssl
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

from . import sites, util
from .config import mixed_port

# IDs are the complete request vocabulary, never a client-supplied URL or HTTP option.
TARGETS = {
    "gpt": ("chatgpt.com", "/"),
    "claude": ("claude.ai", "/"),
    "gemini": ("gemini.google.com", "/app"),
    "openai": ("api.openai.com", "/v1/models"),
    "claudeApi": ("api.anthropic.com", "/v1/models"),
    "google": ("generativelanguage.googleapis.com", "/v1beta/models"),
    "studio": ("aistudio.google.com", "/"),
    "router": ("openrouter.ai", "/api/v1/models"),
    "vercel": ("ai-gateway.vercel.sh", "/v1/models"),
    "netflix": ("www.netflix.com", "/"),
    "yt": ("www.youtube.com", "/"),
    "premium": ("www.youtube.com", "/premium"),
    "disney": ("www.disneyplus.com", "/"),
    "spotify": ("open.spotify.com", "/"),
    "tg": ("web.telegram.org", "/"),
    "x": ("x.com", "/"),
    "discord": ("discord.com", "/"),
    "tik": ("www.tiktok.com", "/"),
}
APIS = {"openai", "claudeApi", "google"}
CATALOGS = {"router", "vercel"}
TITLES = {
    "gpt": r"chatgpt|openai", "claude": r"claude", "gemini": r"gemini", "studio": r"ai studio",
    "netflix": r"netflix", "yt": r"youtube", "premium": r"youtube.*premium|premium.*youtube", "disney": r"disney",
    "spotify": r"spotify", "tg": r"telegram", "x": r"\bx\b|twitter", "discord": r"discord",
    "tik": r"tiktok",
}
LIMIT = 96 * 1024
# Inline page data can push these titles beyond 800 KiB. Prefer gzip, with separate wire and output caps.
LARGE_PAGES = {"gemini", "premium"}
WIRE_LIMIT = 384 * 1024
HTML_LIMIT = 1280 * 1024
TIMEOUT = 5
REDIRECTS = {
    "studio": r"/welcome/?", "tg": r"/[ak]/?", "x": "/home", "gemini": "/app/?", "claude": "/(?:new|chat)/?",
    "netflix": r"/(?:[a-z]{2})(?:-[a-z]{2})?/?", "disney": r"/(?:[a-z]{2})(?:-[a-z]{2})?/?",
    "spotify": r"/intl-[a-z]{2}/?", "tik": r"/(?:explore|foryou)/?",
}


def _redirect(key, path, location):
    host = TARGETS[key][0]
    try:
        url = urlsplit(urljoin("https://" + host + path, location))
        if url.scheme != "https" or url.port not in (None, 443) or url.username is not None:
            return "redirect", ""
    except ValueError:
        return "redirect", ""
    if (key in {"gemini", "studio", "yt", "premium"} and url.hostname == "accounts.google.com"
            and url.path.startswith(("/ServiceLogin", "/v3/signin", "/signin", "/AccountChooser"))):
        return "login", ""
    if url.hostname != host:
        return "redirect", ""
    if re.match(r"^/(?:login|sign-?in|auth/login|i/flow/login)(?:/|$)", url.path):
        return "login", ""
    if url.path in ("/unsupported-country", "/unsupported-region", "/not-available-in-country"):
        return "region", ""
    # Follow at most one known public, same-origin landing page. Discard the query entirely.
    if key in REDIRECTS and path != url.path and re.fullmatch(REDIRECTS[key], url.path, re.I):
        return "redirect", url.path
    return "redirect", ""


def _prefix(key, response):
    encoding = (response.getheader("Content-Encoding") or "identity").lower()
    limit = HTML_LIMIT if key in LARGE_PAGES else LIMIT
    if encoding == "identity":
        return response.read(limit)
    if encoding != "gzip" or key not in LARGE_PAGES:
        return b""
    try:
        compressed = response.read(WIRE_LIMIT)
        reader = zlib.decompressobj(16 + zlib.MAX_WBITS)
        data = reader.decompress(compressed, limit)
        # Never treat a truncated compressed stream or a partial error page as a successful entry.
        return data if reader.eof and not reader.unused_data else b""
    except zlib.error:
        return b""


def classify(key, response, path):
    code = response.status
    if response.getheader("cf-mitigated") == "challenge":
        return "challenge", ""
    if code == 429:
        return "limited", ""
    if code >= 500:
        return "server", ""
    if code in (301, 302, 303, 307, 308):
        return _redirect(key, path, response.getheader("Location") or "")
    if code not in (200, 400, 401, 403, 451):
        return "unexpected", ""
    prefix = _prefix(key, response).decode("utf-8", "ignore")
    lower = prefix.lower()
    title = re.search(r"<title\b[^>]*>\s*([^<]{1,250})", lower)
    head = title[1].strip() if title else ""
    if (re.search(r"just a moment|captcha|security verification|安全验证|verify you are human|attention required", head)
            or "/cdn-cgi/challenge-platform/h/" in lower and "window._cf_chl_opt" in lower):
        return "challenge", ""
    if (re.search(r"not (?:available|supported) in your (?:region|country)|unsupported (?:country|region)"
                  r"|地区不受支持|所在地区暂不支持", head)
            or re.search(r'<h1\b[^>]*>[^<]{0,90}not (?:available|supported) in your (?:country|region)', lower)
            or (code >= 400 and ("unsupported_country_region_territory" in lower
                                 or "user location is not supported" in lower
                                 or "not available in your country" in lower or "region not supported" in lower))):
        return "region", ""
    if key in ("netflix", "yt", "premium", "spotify", "disney") and re.search(
            r"proxy detected|unblocker or proxy|content (?:is )?unavailable|using a vpn|代理或解锁工具", head):
        return "content", ""
    if code == 401 or (key in APIS and code in (400, 403) and
                       re.search(r"unauthenticated|unregistered callers|missing api key|api key not valid", lower)):
        return ("auth" if key in APIS | CATALOGS else "login"), ""
    if code in (403, 451):
        return "denied", ""
    if code != 200:
        return "unexpected", ""
    if key in APIS | CATALOGS:
        # Large public catalogs need only a prefix containing an actual model record.
        if (lower.lstrip().startswith("{") and re.search(r'"(?:data|models)"\s*:\s*\[\s*\{', lower)
                and re.search(r'"(?:id|name)"\s*:\s*"[^"]+"', lower)):
            return "directory", ""
        return "unexpected", ""
    if not re.search(r"<(?:!doctype html|html|head|body)\b", lower):
        return "unexpected", ""
    if re.search(r"\b(?:sign in|log in|login)\b|登录", head):
        return "login", ""
    if re.search(TITLES[key], head) and not re.search(
            r"denied|forbidden|error|unavailable|blocked|not available|unusual traffic|access restricted", head):
        return "normal", ""
    return "unexpected", ""


def _region_hint(key, path):
    # A localized redirect is a site hint, never a vote for the IP's physical location.
    if key in ("netflix", "disney", "spotify"):
        match = re.fullmatch(r"/(?:intl-)?([a-z]{2})(?:-[a-z]{2})?/?", path, re.I)
        if match:
            return match[1].upper()


def _exchange(config, host, deadline, check=None):
    """For the daily path, sample the live handshake only, bound to its own socket."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    port, auth = check[:2] if check else (mixed_port(config), "")
    if port is None:
        raise ValueError
    conn = sites._Tunnel("127.0.0.1", port, timeout=remaining)
    conn.deadline = deadline
    try:
        conn.set_tunnel(host, 443, headers={"Proxy-Authorization": "Basic " + auth} if auth else {})
        conn.connect()
        if not check:
            return sites._route(config, conn.sock.getsockname(), host, .45)
        _, _, key, path = check
        conn.request("GET", path, headers={"User-Agent": "SignalLoft/1.0 (connectivity check)",
                                          "Accept-Encoding": "gzip" if key in LARGE_PAGES else "identity",
                                          "Connection": "close",
                                          "Accept": "application/json" if key in APIS | CATALOGS else "text/html"})
        with conn.getresponse() as response:
            state, redirect = classify(key, response, path)
            return state, response.status, redirect
    finally:
        conn.finish()


def _daily(config, host):
    try:
        return _exchange(config, host, time.monotonic() + TIMEOUT)
    except (OSError, ValueError, http.client.HTTPException):
        return None


def _check(config, key, port, auth):
    host, path = TARGETS[key]
    start = time.monotonic()
    deadline = start + TIMEOUT
    status = None
    try:
        for step in range(2):
            state, status, redirect = _exchange(config, host, deadline, (port, auth, key, path))
            if not redirect:
                break
            if step == 0:
                path = redirect
    except TimeoutError:
        state = "timeout"
    except ssl.SSLError:
        state = "tls"
    except (OSError, ValueError, http.client.HTTPException):
        state = "offline"
    if time.monotonic() >= deadline:
        state = "timeout"
    return {"id": key, "host": host, "state": state, "status": status,
            "ms": round(1000 * (time.monotonic() - start)), "at": util.iso(), "site_hint": _region_hint(key, path)}


def inspect(config, keys, port, auth):
    """A node report uses only its isolated proxy, never the daily route."""
    if not auth or not keys or not set(keys) <= TARGETS.keys():
        raise ValueError
    with ThreadPoolExecutor(4) as checks:
        return list(checks.map(lambda key: _check(config, key, port, auth), keys))


def daily_routes(config):
    """On-demand network diagnostic. Sample a host once even if several services share it."""
    hosts = dict.fromkeys(host for host, _ in TARGETS.values())
    with ThreadPoolExecutor(3) as pool:
        paths = dict(zip(hosts, pool.map(lambda host: _daily(config, host), hosts)))
    return {"ok": True, "checked_at": util.iso(), "routes": [
        {"id": key, "host": host, "route": paths[host]} for key, (host, _) in TARGETS.items()
    ]}
