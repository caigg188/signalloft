"""Public IP intelligence. Only normalized, explicitly allowed fields leave this module."""
from __future__ import annotations

import http.client
import ipaddress
import json
from contextlib import contextmanager
from datetime import datetime, timezone
import math
import re
import ssl
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

from . import __version__, sites
from .config import DEFAULT_MIXED_PORT

NAMES = {"ipquery": "IPQuery", "proxycheck": "proxycheck.io", "ip2location": "IP2Location.io",
         "ipapi": "ipapi.is", "ipfast": "IPfastcheck", "layer3": "Layer3 Intel",
         "iplocate": "IPLocate", "abuse": "AbuseIPDB", "ripe": "RIPEstat BGP", "rir": "RIPEstat RIR", "radar": "Cloudflare Radar"}
LIMIT = 128 * 1024
IPAPI_MAIN = "api.ipapi.is"
IPAPI_BACKUP = "sg.ipapi.is"
IPAPI_BUDGET = 7
IPAPI_CONNECT = 3
KEY_REQUIRED = {"radar": "api.cloudflare.com", "abuse": "api.abuseipdb.com"}


class Unavailable(Exception):
    def __init__(self, state="invalid", retry=0, status=0, reason=""):
        self.state, self.retry = state, retry
        self.status, self.reason = status, reason

    def result(self):
        row = {"state": self.state, "retry_after": self.retry}
        if self.status:
            row["http_status"] = self.status
        if self.reason:
            row["reason"] = self.reason
        return row


def _refusal(status, message="", wait=0):
    # Only fixed codes cross the transport boundary. Error bodies can echo credentials.
    text = message.lower()[:4096] if isinstance(message, str) else ""
    if status == 401 or re.search(r"(?:invalid|expired) (?:api )?key|(?:api )?key (?:is )?(?:invalid|not valid)", text):
        return Unavailable("denied", 0, status, "auth_invalid")
    if "exhaust" in text or "quota" in text or "allowance" in text or "daily limit" in text:
        anonymous = any(w in text for w in ("anonymous", "unregistered", "without an api key")) or (
            "free" in text and re.search(r"\b100\b", text))
        return Unavailable("limited", wait or 86400, status, "anonymous_quota" if anonymous else "daily_quota")
    if status == 429 or any(w in text for w in ("rate limit", "too many requests", "per second")):
        return Unavailable("limited", wait or 300, status, "rate_limit")
    return Unavailable("denied", wait, status, "restricted")


class _RetryIPAPI(Exception):
    """Only raised before the first HTTPS request can have been sent."""


def public_ip(value):
    if not isinstance(value, str) or len(value) > 45 or "%" in value:
        raise ValueError
    addr = ipaddress.ip_address(value.strip())
    if (not addr.is_global or addr.is_multicast or addr.is_reserved or
            getattr(addr, "ipv4_mapped", None) or getattr(addr, "is_site_local", False)):
        raise ValueError
    return str(addr)


def _wait(header):
    try:
        return int(header) if header.isdigit() else math.ceil(parsedate_to_datetime(header).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, OSError):
        return 60


@contextmanager
def _ipapi_connection(host, port, deadline):
    # Each attempt gets a fresh CONNECT tunnel. HTTPSConnection verifies the
    # tunnel hostname and uses it as Host, never a redirect or response field.
    if host not in (IPAPI_MAIN, IPAPI_BACKUP):
        raise ValueError
    now = time.monotonic()
    end = min(now + IPAPI_CONNECT, deadline) if host == IPAPI_MAIN else deadline
    if end <= now:
        raise TimeoutError
    conn = sites._Tunnel("127.0.0.1", port, timeout=end - now)
    conn.deadline = end
    try:
        conn.set_tunnel(host, 443, headers={})
        try:
            conn.connect()
            if time.monotonic() >= end:
                raise TimeoutError
        except ssl.SSLCertVerificationError:
            raise
        except (TimeoutError, ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError) as exc:
            if conn.stage == "proxy" or host != IPAPI_MAIN:
                raise
            reason = "timeout" if isinstance(exc, TimeoutError) or time.monotonic() >= end else (
                "tls" if isinstance(exc, ssl.SSLError) else "offline")
            raise _RetryIPAPI(reason) from None

        # No retries from this point, including a partial write or a slow body.
        if end < deadline:
            conn.set_deadline(deadline)
        conn.auto_open = False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        conn.sock.settimeout(remaining)
        yield conn
        if time.monotonic() >= deadline:
            raise TimeoutError
    except ssl.SSLCertVerificationError:
        raise
    except (OSError, http.client.HTTPException, ValueError):
        # The absolute deadline closes the socket even when a server trickles
        # data. An interrupted read can surface as EOF or incomplete JSON.
        if time.monotonic() >= deadline:
            raise TimeoutError from None
        raise
    finally:
        conn.finish()


@contextmanager
def _connection(host, port, auth, deadline):
    if deadline is not None:
        with _ipapi_connection(host, port, deadline) as conn:
            yield conn
        return
    conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=7)
    try:
        conn.set_tunnel(host, 443, headers={"Proxy-Authorization": "Basic " + auth} if auth else {})
        yield conn
    finally:
        conn.close()


def check_connection(source, port):
    """Check the two key-required services without submitting an unauthorized query."""
    if port is None:
        return {"state": "offline"}
    conn = sites._Tunnel("127.0.0.1", port, timeout=7)
    conn.deadline = time.monotonic() + 7
    try:
        conn.set_tunnel(KEY_REQUIRED[source], 443)
        conn.connect()
        return {"state": "connected"}
    except TimeoutError:
        return {"state": "timeout"}
    except ssl.SSLError:
        return {"state": "tls"}
    except (http.client.HTTPException, OSError):
        return {"state": "offline"}
    finally:
        conn.finish()


def request(host, path, *, key="", port=DEFAULT_MIXED_PORT, auth="", plain=False, deadline=None):
    """Explicit local CONNECT only. Never follow redirects."""
    with _connection(host, port, auth, deadline) as conn:
        headers = {"User-Agent": "SignalLoft/" + __version__, "Accept": "text/plain" if plain else "application/json"}
        if key:
            if host in ("proxycheck.io", "api.abuseipdb.com"):
                headers["Key"] = key
            else:
                headers["Authorization"] = "Bearer " + key
        conn.request("GET", path, headers=headers)
        with conn.getresponse() as response:
            if response.status != 200:
                header = response.getheader("Retry-After", "")
                wait = min(max(1, _wait(header)), 604800) if header else 0
                if response.status not in (401, 403, 429):
                    raise Unavailable("failed", wait, response.status, "http_error")
                if response.status == 429 and host in (IPAPI_MAIN, IPAPI_BACKUP) and not key:
                    wait = max(wait, 86400 - int(time.time()) % 86400)
                message = ""
                if host == "proxycheck.io":
                    try:
                        body = response.read(4097)
                        if len(body) <= 4096:
                            message = _obj(json.loads(body)).get("message")
                    except (OSError, ValueError, RecursionError, http.client.HTTPException):
                        pass
                raise _refusal(response.status, message, wait)
            limit = 128 if plain else LIMIT
            result = response.read(limit + 1)
            if not result or len(result) > limit:
                raise Unavailable()
            if plain:
                return public_ip(result.decode("ascii").strip())
            data = json.loads(result)
            if not isinstance(data, dict):
                raise Unavailable()
            return data


def _text(v):
    if not isinstance(v, str) or v.strip().lower() in ("", "-", "n/a", "unknown", "null"):
        return ""
    return " ".join(v.split())[:160]


def _obj(v):
    return v if isinstance(v, dict) else {}


def _number(v, lo=0, hi=100):
    if isinstance(v, str) and re.fullmatch(r"-?\d{1,10}(?:\.\d{1,18})?", v):
        v = float(v)
    if type(v) in (int, float) and lo <= v <= hi:
        return v


def _asn(v):
    m = re.fullmatch(r"(?:AS)?(\d{1,10})", str(v), re.I)
    return int(m[1]) if m and 0 < int(m[1]) < 4294967295 else None


def _geo(d):
    code = _text(d.get("country_code")).upper()
    return {"code": code if re.fullmatch("[A-Z]{2}", code) else "",
            "country": _text(d.get("country_name") or d.get("country")),
            "region": _text(d.get("region_name") or d.get("state") or d.get("region")),
            "city": _text(d.get("city_name") or d.get("city")),
            "timezone": _text(d.get("timezone") or d.get("time_zone")),
            "lat": _number(d.get("latitude", d.get("lat")), -90, 90),
            "lon": _number(d.get("longitude", d.get("lon")), -180, 180)}


def _flags(d, **keys):
    return {k: d[field] for k, field in keys.items() if type(d.get(field)) is bool}


def _address_record(data, ip):
    if public_ip(data.get("ip")) != ip:
        raise Unavailable()


def exit_info(port, auth):
    """No target in the URL. The isolated node is the caller."""
    d = request("api-ipv4.ip.sb", "/geoip", port=port, auth=auth)
    address = public_ip(d.get("ip"))
    if ":" in address:
        raise Unavailable("invalid", 0, 200, "address_family")
    return address, dict(id="ipsb", state="ok", **_sb_fields(d))


def _sb_fields(d):
    return dict(asn=_asn(d.get("asn")),
                org=_text(d.get("asn_organization") or d.get("organization") or d.get("isp")), geo=_geo(d))


def _ipsb(ip, key, port):
    d = request("api.ip.sb", "/geoip/" + ip, port=port)
    _address_record(d, ip)
    return _sb_fields(d)


def _ipquery(ip, key, port):
    d = request("api.ipquery.io", "/" + ip, port=port)
    _address_record(d, ip)
    isp, risk = _obj(d.get("isp")), _obj(d.get("risk"))
    return dict(asn=_asn(isp.get("asn")), org=_text(isp.get("org") or isp.get("isp")),
                geo=_geo(_obj(d.get("location"))), score=_number(risk.get("risk_score")),
                signals=_flags(risk, proxy="is_proxy", vpn="is_vpn", tor="is_tor",
                               hosting="is_datacenter", mobile="is_mobile"))


def _proxycheck(ip, key, port):
    d = request("proxycheck.io", "/v3/" + ip, key=key, port=port)
    if d.get("status") not in ("ok", "warning"):
        refusal = _refusal(200, d.get("message"))
        if d.get("status") == "denied" or refusal.reason != "restricted":
            raise refusal
        raise Unavailable("failed", 0, 200, "invalid_response")
    item = next((_obj(v) for k, v in d.items() if re.fullmatch("[0-9a-fA-F:.]+", k)
                 and public_ip(k) == ip), {})
    net, risk = _obj(item.get("network")), _obj(item.get("detections"))
    return dict(asn=_asn(net.get("asn")), org=_text(net.get("organisation") or net.get("provider")),
                geo=_geo(_obj(item.get("location"))), hostname=_text(net.get("hostname")),
                key_unconfirmed=bool(key), auth_confirmed=False,
                usage=_text(net.get("type")), score=_number(risk.get("risk")),
                signals=_flags(risk, proxy="proxy", vpn="vpn", tor="tor", hosting="hosting",
                               compromised="compromised", scraper="scraper", anonymous="anonymous"))


def _ip2location(ip, key, port):
    d = request("api.ip2location.io", "/?" + urlencode({"ip": ip}), port=port)
    if _obj(d.get("error")).get("error_code") in ("IP_QUERY_LIMIT_EXCEEDED", "IP_QUERY_LIMIT_REACHED"):
        raise Unavailable("limited", 86400, 200, "daily_quota")
    _address_record(d, ip)
    return dict(asn=_asn(d.get("asn")), org=_text(d.get("as")), geo=_geo(d),
                signals=_flags(d, public_proxy="is_proxy"))


def _ipapi(ip, key, port, *, host, deadline):
    d = request(host, "/?" + urlencode({"q": ip}), key=key, port=port, deadline=deadline)
    _address_record(d, ip)
    a = _obj(d.get("asn"))
    # Anonymous responses have a docs link and a short "AS123 Organization" string.
    short = re.fullmatch(r"(?:AS)?(\d{1,10})(?:\s+(.+))?", _text(d.get("asn")), re.I)
    nested_asn = _asn(a.get("asn"))
    signals = _flags(d, proxy="is_proxy", vpn="is_vpn", tor="is_tor", hosting="is_datacenter",
                     mobile="is_mobile", abuser="is_abuser", anycast="is_anycast")
    return dict(asn=_asn(short[1]) if short else nested_asn,
                org=_text((short[2] if short else a.get("org")) or d.get("company")),
                geo=_geo(_obj(d.get("location")) or d), hostname=_text(d.get("hostname")),
                as_type=_text(a.get("type")), company_type=_text(_obj(d.get("company")).get("type")),
                basic=not key or "docs" in d or not (nested_asn or signals), signals=signals)


def _ipfast(ip, key, port):
    result = request("ipfastcheck.com", "/short/" + ip, port=port)
    if result.get("ok") is not True:
        raise Unavailable()
    d = _obj(result.get("data"))
    _address_record(d, ip)
    net, flags = _obj(d.get("net")), _obj(d.get("flags"))
    geo = _geo(_obj(d.get("geo")))
    geo["timezone"] = _text(_obj(d.get("time")).get("timezone"))
    # This field names known open proxies, not all intermediaries.
    signals = _flags(flags, public_proxy="proxy", vpn="vpn", tor="tor", hosting="hosting",
                     mobile="mobile", fraud="fraud", scam="scam", abuser="abuse")
    signals.update(_flags(_obj(d.get("extra")), blocklist="blocklist"))
    return dict(asn=_asn(net.get("asn")), org=_text(net.get("isp") or net.get("org")), geo=geo,
                usage=_text(_obj(d.get("usage")).get("key")),
                score=_number(d.get("risk")), signals=signals)


def _layer3(ip, key, port):
    if ":" in ip:
        raise Unavailable("unsupported")
    d = request("api.layer3intel.com", "/open/" + ip, port=port)
    _address_record(d, ip)
    net, loc = _obj(d.get("network")), _obj(d.get("location"))
    return dict(asn=_asn(net.get("asn")), org=_text(net.get("name") or net.get("company")),
                geo=_geo({**loc, "country_code": loc.get("country")}),
                as_type=_text(net.get("type")), classification=_text(d.get("type")),
                score=_number(_obj(d.get("risk")).get("score")),
                signals=_flags(_obj(d.get("flags")), proxy="proxy", vpn="vpn", tor="tor",
                               hosting="hosting", relay="relay", anonymous="anonymizer"))


def _iplocate(ip, key, port):
    d = request("iplocate.io", "/api/lookup/" + ip, port=port)
    _address_record(d, ip)
    net, risk = _obj(d.get("asn")), _obj(d.get("privacy"))
    return dict(asn=_asn(net.get("asn")), org=_text(net.get("name")), geo=_geo(d),
                as_type=_text(net.get("type")), signals=_flags(
                    risk, abuser="is_abuser", proxy="is_proxy", tor="is_tor", vpn="is_vpn",
                    anonymous="is_anonymous", hosting="is_hosting", relay="is_icloud_relay"))


def _abuse(ip, key, port):
    if not key:
        raise Unavailable("unconfigured")
    query = urlencode({"ipAddress": ip, "maxAgeInDays": 30})
    row = _obj(request(KEY_REQUIRED["abuse"], "/api/v2/check?" + query, key=key, port=port).get("data"))
    if public_ip(row.get("ipAddress")) != ip:
        raise Unavailable()
    reports, reporters = row.get("totalReports"), row.get("numDistinctUsers")
    confidence = _number(row.get("abuseConfidenceScore"))
    if (type(reports) is not int or type(reporters) is not int or confidence is None
            or not 0 <= reporters <= reports <= 10**9):
        raise Unavailable()
    last = row.get("lastReportedAt")
    if last:
        when = datetime.fromisoformat(last.replace("Z", "+00:00")) if isinstance(last, str) else None
        if not when or not when.tzinfo or when > datetime.now(timezone.utc):
            raise Unavailable()
        last = when.isoformat()
    return dict(reports=reports, reporters=reporters, confidence=confidence, last_report=last or None,
                signals={"abuser": reports > 0})


def _rir(ip, key, port):
    params = urlencode({"resource": ip, "lod": 2})
    result = request("stat.ripe.net", "/data/rir/data.json?" + params, port=port)
    d = _obj(result.get("data"))
    addr = ipaddress.ip_address(ip)
    if (result.get("status") != "ok" or not isinstance(d.get("rirs"), list)
            or ipaddress.ip_network(d.get("resource")) != ipaddress.ip_network(addr)):
        raise Unavailable()
    # RIR delegated stats describe the registered holder. Keep separate from BGP and GeoIP.
    matches = []
    for row in d["rirs"]:
        if _text(_obj(row).get("status")).upper() not in ("ALLOCATED", "ASSIGNED", "LEGACY"):
            continue
        prefix = ipaddress.ip_network(_text(row.get("resource")))
        if addr in prefix:
            matches.append((prefix, row))
    if not matches:
        raise Unavailable("empty")
    length = max(prefix.prefixlen for prefix, _ in matches)
    records = [r for prefix, r in matches if prefix.prefixlen == length]
    countries = {_text(r.get("country")).upper() for r in records}
    if len(countries) != 1:
        raise Unavailable("ambiguous")
    code = countries.pop()
    if not re.fullmatch("[A-Z]{2}", code) or code in ("AP", "EU", "ZZ", "XX"):
        raise Unavailable("empty")
    row = records[0]
    return dict(registered_code=code, registry=_text(row.get("rir")),
                prefix=_text(row.get("resource")), registered=_text(row.get("registration"))[:10])


def _ripe(ip, key, port):
    d = request("stat.ripe.net", "/data/network-info/data.json?" + urlencode({"resource": ip}), port=port)
    data = _obj(d.get("data"))
    if d.get("status") != "ok" or not isinstance(data.get("asns"), list):
        raise Unavailable()
    if not data["asns"] and not data.get("prefix"):
        raise Unavailable("empty")
    prefix = ipaddress.ip_network(data["prefix"])
    origins = [_asn(a) for a in data["asns"]]
    if ipaddress.ip_address(ip) not in prefix or not all(origins):
        raise Unavailable()
    return {"prefix": str(prefix), "asns": sorted(set(origins))}


def _radar(asn, key, port):
    params = urlencode({"asn": asn, "dateRange": "7d", "format": "json"})
    d = request(KEY_REQUIRED["radar"], "/client/v4/radar/http/summary/bot_class?" + params, key=key, port=port)
    result = _obj(d.get("result"))
    meta, stats = _obj(result.get("meta")), result.get("summary_0")
    if d.get("success") is not True or meta.get("normalization") != "PERCENTAGE":
        raise Unavailable()
    if stats == {} or _obj(meta.get("confidenceInfo")).get("level") == 0:
        raise Unavailable("empty")
    human, bot = _number(stats["human"]), _number(stats["bot"])
    if human is None or bot is None or abs(human + bot - 100) > .01:
        raise Unavailable()
    return dict(asn=asn, human=human, bot=bot, updated=_text(meta.get("lastUpdated")))


SOURCES = {"ipquery": _ipquery, "proxycheck": _proxycheck, "ip2location": _ip2location,
           "ipapi": _ipapi, "ipfast": _ipfast, "layer3": _layer3,
           "iplocate": _iplocate, "abuse": _abuse, "ripe": _ripe, "rir": _rir, "radar": _radar}


def lookup(source, target, key, *, port=DEFAULT_MIXED_PORT):
    if port is None:
        return {"state": "offline"}
    if source != "ipapi":
        return _lookup(source, target, key, port)
    deadline = time.monotonic() + IPAPI_BUDGET
    try:
        return _lookup(source, target, key, port, host=IPAPI_MAIN, deadline=deadline)
    except _RetryIPAPI as exc:
        row = _lookup(source, target, key, port, host=IPAPI_BACKUP, deadline=deadline)
        return {**row, "primary_error": exc.args[0]}


def _lookup(source, target, key, port, **options):
    try:
        row = (_ipsb if source == "ipsb" else SOURCES[source])(target, key, port, **options)
        geo = row.get("geo") or {}
        if not (row.get("asn") or row.get("prefix") or row.get("signals") or row.get("org")
                or row.get("usage") or row.get("classification") or geo.get("code") or geo.get("country") or geo.get("city")
                or row.get("score") is not None):
            raise Unavailable()
        return {"state": "ok", **row}
    except Unavailable as exc:
        return exc.result()
    except TimeoutError:
        return {"state": "timeout"}
    except ssl.SSLError:
        return {"state": "tls"}
    except (http.client.HTTPException, OSError):
        return {"state": "offline"}
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return {"state": "invalid"}
