from __future__ import annotations

import hmac
import html as html_utils
import json
import logging
import math
import mimetypes
import re
import sqlite3
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import yaml

from . import (
    __version__,
    build,
    clash_api,
    fetch_routes,
    importer,
    ip_quality,
    ip_refresh,
    monitor,
    network,
    quota,
    resources,
    service_log,
    site_diagnostics,
    sites,
    subscriptions,
    tg_channel,
    util,
    verge,
)
from .config import current_profile_path, load_sources, mixed_port, service_groups
from .refresh import RefreshManager
from .reminders import Conflict, Reminders
from .telegram import BotError
from .tg_pairing import PairError
from .tg_settings import Settings as TelegramSettings
from .rulesets import available_ruleset, rule_set_status
from .state import ProfileChanged, StateStore
from .usage import SettingsChanged, Usage

log = logging.getLogger("signalloft.server")
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
PROFILE_UPDATE_HOURS = 1
IP_POST_LIMITS = {"/api/ip-recall": 4096, "/api/ip-observe": 512, "/api/ip-quality": 128, "/api/ip-history": 80}


class SignalLoftApp:
    def __init__(self, config: dict, store: StateStore, refresher: RefreshManager, *, logs=None):
        self.config = config
        self.store = store
        self.refresher = refresher
        self.logs = logs if logs is not None else service_log.ServiceLog(config)
        self.storage = resources.Storage(config, self.logs)
        self.ip_quality = ip_quality.ManualLookup(config, store)
        self.exits = ip_refresh.Refresh(self.ip_quality, refresher)
        self.probes = threading.BoundedSemaphore(4)
        self.probe_lock = threading.Lock()
        self.inflight = set()
        self.retry_at = {}
        self.imports = importer.Imports(refresher)
        self.import_lock = self.imports.lock
        self.setup = verge.Setup(config, store)
        self.usage = Usage(config, store)
        self.reminders = Reminders(config, store)
        self.telegram = TelegramSettings(self.reminders)
        self.site_diagnostics = site_diagnostics.SiteDiagnostics(config)

    def manual_probe(self, node, kind, version=None):
        if not isinstance(kind, str) or (node is not None and not isinstance(node, str)):
            raise ValueError
        # One writer per target prevents two tabs from claiming the same new URL history.
        key = (node, kind)
        with self.probe_lock:
            if key in self.inflight:
                return None
            wait = self.retry_at.get(key, 0) - time.monotonic()
            if wait > 0:
                return {"ok": True, "state": "limited", "available": False, "skipped": True,
                        "retry_after": math.ceil(wait), "checked_at": util.iso()}
            self.inflight.add(key)
        try:
            if node is not None:
                return network.probe(self.config, node, kind, store=self.store, version=version)
            if self.site_diagnostics.is_site(kind):
                result = self.site_diagnostics.check_site(kind)
                if result.get("retry_after"):
                    with self.probe_lock:
                        self.retry_at[key] = time.monotonic() + result["retry_after"]
                return self.site_diagnostics.record(kind, result, "manual")
            result = network.diagnose(self.config, kind)
            return result
        finally:
            with self.probe_lock:
                self.inflight.discard(key)

    def auto_site_probe(self, kind):
        """Run one scheduled check through the same concurrency gate as manual jobs."""
        if not self.site_diagnostics.is_site(kind) or not self.probes.acquire(blocking=False):
            return None
        key = (None, kind)
        try:
            with self.probe_lock:
                if key in self.inflight or self.retry_at.get(key, 0) - time.monotonic() > 0:
                    return None
                self.inflight.add(key)
            try:
                result = self.site_diagnostics.check_site(kind)
                if result.get("retry_after"):
                    with self.probe_lock:
                        self.retry_at[key] = time.monotonic() + result["retry_after"]
                return result
            finally:
                with self.probe_lock:
                    self.inflight.discard(key)
        finally:
            self.probes.release()

    @property
    def checking(self) -> bool:
        return self.store.check_lock.locked()

    def clash_get(self, path: str, timeout: float = 1.5) -> dict[str, Any] | None:
        return clash_api.request(self.config, path, timeout=timeout)

    def check_async(self) -> bool:
        if not self.store.check_lock.acquire(blocking=False):
            return False

        def run() -> None:
            try:
                monitor.run_check(self.config, self.store)
            except Exception:
                log.exception("manual google check failed")
            finally:
                self.store.check_lock.release()

        threading.Thread(target=run, daemon=True).start()
        return True

    def status(self) -> dict[str, Any]:
        state = self.store.state
        cfg = self.config
        sources: list[dict[str, Any]] = []
        inventory = load_sources(cfg)
        base = subscriptions.revision_base(inventory, state)
        routes = fetch_routes.catalog(cfg, inventory, self.store.load_source_cache, for_sources=inventory)
        for src in inventory:
            sid = src["id"]
            s = state.get("sources", {}).get(sid, {})
            policy = state.get("selections", {}).get(sid, {})
            usage = s.get("usage") or {}
            upload = usage.get("upload")
            download = usage.get("download")
            total = usage.get("total")
            remaining = None
            if isinstance(upload, (int, float)) and isinstance(download, (int, float)) and isinstance(total, (int, float)):
                remaining = max(0, int(total - upload - download))
            sources.append({
                "id": sid,
                "label": src.get("label", sid),
                "ok": bool(s.get("ok")),
                "stale": bool(s.get("stale")),
                "error": s.get("error", ""),
                "usage": usage,
                "reset_rule": quota.rule_for(src),
                "reset_date": s.get("reset_date"),
                "remaining": remaining,
                "nodes": s.get("nodes", 0),
                "regions": s.get("regions", {}),
                "kind": src.get("kind", "remote"),
                "format": s.get("format") or ("Clash YAML" if s.get("nodes") else ""),
                "available": s.get("available", s.get("nodes", 0)),
                "raw_count": s.get("raw_count", s.get("nodes", 0)),
                "skipped": s.get("skipped", 0),
                "skip_reasons": s.get("skip_reasons", {}),
                "candidate": s.get("candidate"),
                "needs_review": bool(s.get("needs_review")),
                "review": s.get("review"),
                "incident": s.get("incident"),
                "strategy": policy.get("strategy", "smart") if policy and src.get("kind") != "manual" else None,
                "authorized": subscriptions.authorized(cfg, src, policy),
                "pending_recovery": bool(s.get("ok") and state.get("alerts", {}).get(sid, {}).get("alerted")),
                "future": state.get("selections", {}).get(sid, {}).get("future", True),
                "revision": subscriptions.revision(inventory, state, sid, base=base),
                **fetch_routes.status(src, routes),
                "attempts": s.get("attempts", []),
                "changed": s.get("changed"),
                "interval": None if src.get("kind") == "manual" else src.get("refresh_hours"),
                "last_success_at": s.get("last_success_at"),
                "last_attempt_at": s.get("last_attempt_at"),
                "last_failure_at": s.get("last_failure_at"),
                "next_refresh_at": s.get("next_refresh_at"),
                "consecutive_failures": s.get("consecutive_failures", 0),
            })
        profile = state.get("profile") or {}
        clash_state = state.get("clash") or {}
        check = state.get("check") or {}
        profile_hash = state.get("profile_hash")
        pending = bool(profile_hash and clash_state.get("last_served_hash") != profile_hash)
        connected = self.clash_get("/version") is not None
        index = state.get("usage_index") or {}
        published = index.get("groups", []) if index.get("hash") == profile_hash else []
        ai, google = service_groups(cfg["clash"], published)

        def selection(group):
            data = self.clash_get("/proxies/" + urllib.parse.quote(group, safe="")) if connected else None
            return {"group": group, "now": (data or {}).get("now")}

        ai_selection = selection(ai)
        return {
            "ok": True,
            "version": __version__,
            "now": util.iso(),
            "refreshing": self.refresher.running,
            "refresh_job": self.refresher.job(),
            "reminders": self.reminders.info(),
            "checking": self.checking,
            "ip_history_revision": self.ip_quality.history.revision,
            "sources": sources,
            "profile": {
                "name": cfg["paths"].get("profile_name", "本机聚合"),
                "nodes": profile.get("nodes", 0),
                "groups": profile.get("groups", 0),
                "regions": profile.get("regions", {}),
                "sources": profile.get("sources", {}),
                "generated_at": state.get("generated_at"),
                "last_build_at": state.get("last_build_at"),
                "hash": (profile_hash or "")[:12],
                "pending_clash_update": pending,
                "last_clash_fetch": clash_state.get("last_served_at"),
                "last_error": state.get("last_error", ""),
                "rules_path": cfg["paths"]["rules"],
            },
            "clash": {
                "connected": connected,
                "mixed_port": mixed_port(cfg),
                "last_served_at": clash_state.get("last_served_at"),
                "pending": pending,
            },
            "ai": ai_selection,
            "google": selection(google) if google != ai else ai_selection,
            "check": check,
            "rulesets": rule_set_status(cfg, self.store),
            "history": self.store.check_history(36),
            "config": {
                "refresh_hours": cfg.get("refresh_hours", 6),
                "monitor_schedule": cfg.get("monitor", {}).get("schedule", "09:00") if cfg.get("monitor", {}).get("enabled", True) else None,
                "setup_pending": bool(cfg.get("onboarding") and not state.get("setup_done")),
                "port": cfg["server"]["port"],
                "profile_update_minutes": PROFILE_UPDATE_HOURS * 60,
                "ip_quality": True,
            },
        }

    @staticmethod
    def subscription_userinfo(state) -> str:
        complete = True
        upload = download = total = 0
        expires: list[int] = []
        for sid in state.get("profile", {}).get("sources", {}):
            usage = (state.get("sources", {}).get(sid, {}) or {}).get("usage") or {}
            if not all(isinstance(usage.get(k), int) for k in ("upload", "download", "total", "expire")):
                complete = False
                break
            upload += usage["upload"]
            download += usage["download"]
            total += usage["total"]
            expires.append(usage["expire"])
        if not complete or not expires:
            return ""
        return f"upload={upload}; download={download}; total={total}; expire={min(expires)}"


class Handler(BaseHTTPRequestHandler):
    server_version = "signalloft/" + __version__

    @property
    def app(self) -> SignalLoftApp:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        # Never record request bodies, query strings, subscription paths or headers.
        path = getattr(self, "path", "").split("?", 1)[0]
        if path.startswith(("/api/settings/", "/static/")):
            return
        if path == "/api/refresh" and self.command == "GET":
            return
        if path in ("/api/usage", "/api/usage/app-icons", "/api/status", "/api/network", "/api/system", "/api/connections"):
            return
        # Log only known operations. Even the path or HTTP method may contain user input.
        method = getattr(self, "command", "")
        if method == "POST" and path.startswith("/api/telegram/"):
            log.info("Telegram settings request")
        elif method in ("GET", "POST") and path in ("/", "/api/refresh", "/api/check", "/api/ip-quality"):
            log.info("%s %s", method, path)

    def _send_bytes(self, status: int, data: bytes, content_type: str, headers: dict[str, str] | None = None) -> bool:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                             "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        try:
            self.end_headers()
            sent = self.wfile.write(data)
            self.wfile.flush()
            return sent == len(data)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
            return False

    def _send_json(self, status: int, data: Any) -> None:
        self._send_bytes(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _send_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8", headers: dict[str, str] | None = None) -> bool:
        return self._send_bytes(status, text.encode("utf-8"), content_type, headers)

    def _local_host(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host", "").lower() in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _auth_ui(self) -> bool:
        if not self._local_host():
            return False
        expected = str(self.app.config["server"]["ui_token"])
        got = self.headers.get("X-SignalLoft-Token", "")
        return bool(got) and hmac.compare_digest(got.encode(), expected.encode())

    def _auth_sub(self, token: str) -> bool:
        expected = str(self.app.config["server"]["sub_token"])
        return bool(token) and hmac.compare_digest(token.encode(), expected.encode())

    def _check_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_address[1]
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    def _static(self, rel: str) -> None:
        target = (WEB_DIR / rel).resolve()
        if not target.is_relative_to(WEB_DIR.resolve()) or not target.is_file():
            self._send_text(404, "not found")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send_bytes(200, target.read_bytes(), ctype)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/healthz":
            self._send_json(200, {"ok": True, "version": __version__})
            return
        if path.startswith("/sub/") and path.endswith("/clash.yaml"):
            token = path[len("/sub/"):-len("/clash.yaml")]
            if not self._auth_sub(token):
                self._send_text(404, "not found")
                return
            profile_path = current_profile_path(self.app.config)
            store = self.app.store
            with store.lock:
                state = store.state
                digest = state.get("profile_hash")
                text = build._published_text(profile_path, digest)
                userinfo = self.app.subscription_userinfo(state)
                if text is None and digest and not state.get("last_error"):
                    store.update(lambda s: s.update(last_error="已发布文件校验失败，请重新生成聚合"))
            if text is None:
                self._send_text(503, "subscription is not ready")
                if self.app.refresher.due():
                    self.app.refresher.start(force=False, reason="subscription")
                return
            headers = {
                "profile-update-interval": str(PROFILE_UPDATE_HOURS),
                "content-disposition": "attachment; filename*=UTF-8''%E6%9C%AC%E6%9C%BA%E8%81%9A%E5%90%88.yaml",
                "profile-web-page-url": f"http://127.0.0.1:{self.app.config['server']['port']}/",
            }
            if userinfo:
                headers["subscription-userinfo"] = userinfo
            if self._send_text(200, text, "text/yaml; charset=utf-8", headers):
                with store.lock:
                    if store.state.get("profile_hash") == digest:
                        store.mark_served(digest)
            if self.app.refresher.due():
                self.app.refresher.start(force=False, reason="subscription")
            return
        if path == "/" or path == "/index.html":
            if not self._local_host():
                self._send_text(403, "forbidden")
                return
            try:
                html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
            except OSError:
                self._send_text(500, "web assets missing")
                return
            html = html.replace("__UI_TOKEN__", html_utils.escape(str(self.app.config["server"]["ui_token"])))
            self._send_text(200, html, "text/html; charset=utf-8")
            return
        if path.startswith("/static/"):
            self._static(path[len("/static/"):])
            return
        if path == "/favicon.ico":
            self._static("brand/favicon.ico")
            return
        if path.startswith("/rulesets/") and path.endswith(".yaml"):
            rest = path[len("/rulesets/"):-len(".yaml")]
            token, sep, name = rest.partition("/")
            if not sep or not self._auth_sub(token) or "/" in name or not name:
                self._send_text(404, "not found")
                return
            file_path = available_ruleset(self.app.config, name)
            if not file_path or not file_path.is_file():
                self._send_text(404, "rule-set not ready")
                return
            self._send_text(200, file_path.read_text(encoding="utf-8"), "text/yaml; charset=utf-8")
            return
        if path in ("/api/settings/resources", "/api/settings/keys", "/api/settings/logs", "/api/settings/privacy", "/api/settings/exits"):
            self._settings(path, parsed.query, write=False)
            return
        if path in ("/api/usage", "/api/usage/rank", "/api/usage/app-icons"):
            if not self._auth_ui():
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return
            try:
                if path == "/api/usage/app-icons":
                    result = self.app.usage.app_icons(parsed.query)
                else:
                    result = self.app.usage.report(parsed.query, path.endswith("/rank"))
            except ValueError:
                self._send_json(400, {"ok": False, "error": "统计查询条件无效"})
                return
            except (sqlite3.Error, OSError):
                self._send_json(503, {"ok": False, "error": "统计数据暂不可用"})
                return
            self._send_json(200, result)
            return
        if path == "/api/refresh":
            if not self._auth_ui():
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return
            ticket = urllib.parse.parse_qs(parsed.query).get("ticket", [""])[0]
            job = self.app.refresher.job(ticket)
            self._send_json(200, {"ok": True, "job": job})
            return
        if path in ("/api/status", "/api/history", "/api/network", "/api/system", "/api/connections",
                    "/api/site-diagnostics"):
            if not self._auth_ui():
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return
            if path == "/api/network":
                result = network.snapshot(self.app.config, self.app.store, include_system=parsed.query != "system=none")
            elif path == "/api/site-diagnostics":
                result = self.app.site_diagnostics.snapshot()
            elif path == "/api/system":
                if parsed.query not in ("view=home", "view=exits"):
                    self._send_json(400, {"ok": False, "error": "无效的页面"})
                    return
                ports = self.app.config.get("local", {}).get("proxy_ports", ())
                system = network.local_network(parsed.query.split("=")[1], proxy_ports=ports)
                result = {"ok": True, "system": system}
            elif path == "/api/connections":
                result = self.app.usage.connections()
            elif path == "/api/history":
                result = {"ok": True, "history": self.app.store.check_history(36)}
            else:
                result = self.app.status()
            self._send_json(200, result)
            return
        self._send_text(404, "not found")

    def _settings(self, path, query, *, write):
        if (self.client_address[0] not in ("127.0.0.1", "::1") or not self._auth_ui()
                or not self._check_origin() or (write and (
                    self.headers.get("Origin") != "http://" + self.headers.get("Host", "")
                    or self.headers.get_content_type() != "application/json"))):
            self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        name = path.rsplit("/", 1)[-1]
        try:
            if query and not (name == "resources" and query == "refresh=1"):
                raise ValueError
            if write:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048 or self.headers.get("Transfer-Encoding"):
                    raise ValueError
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError
            if name == "keys":
                keys = self.app.ip_quality
                if write and "verify" in body:
                    status = keys.verify_key(body)
                elif write and "check" in body:
                    status = keys.check_source(body)
                else:
                    status = keys.change_key(body) if write else keys.key_status()
                data = {"keys": {k: v for k, v in status.items() if v["state"] != "builtin"},
                        "builtin": {k: v for k, v in status.items() if v["state"] == "builtin"}}
            elif name == "logs":
                data = self.app.logs.change(body) if write else {"logs": self.app.logs.status()}
            elif name == "exits":
                options = self.app.exits.options(body if write else None)
                if options is None:
                    raise SettingsChanged
                data = {"updates": options}
            elif name == "privacy":
                if write:
                    if set(body) != {"settings", "expected"} or not all(isinstance(v, dict) for v in body.values()):
                        raise ValueError
                    if not all(type(v) is bool for v in body["expected"].values()):
                        raise ValueError
                    data = self.app.usage.change("settings", body["settings"], expected=body["expected"])
                else:
                    data = {"settings": self.app.usage.preferences(), "updates": self.app.exits.options()}
            else:
                data = {"sample": resources.sample(), "sizes": self.app.storage.snapshot(refresh=bool(query))}
        except ip_quality.QualityError as exc:
            self._send_json(exc.status, {"ok": False, "error": str(exc)})
        except (SettingsChanged, service_log.Conflict):
            self._send_json(409, {"ok": False, "error": "设置或归档已变化，请重新载入后确认"})
        except (ValueError, RecursionError, OverflowError):
            self._send_json(400, {"ok": False, "error": "设置无效，请检查输入内容"})
        except (OSError, sqlite3.Error):
            self._send_json(503, {"ok": False, "error": "本机数据暂不可用，请检查文件权限和剩余空间"})
        else:
            self._send_json(200, {"ok": True, **data})

    def _ip_quality(self, path: str) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = IP_POST_LIMITS[path]
            if not 0 < length <= limit or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
            if path == "/api/ip-history":
                basic = set(body) == {"basic"} and body["basic"] is True
                if body and not basic and (set(body) != {"before"} or not isinstance(body["before"], str)
                             or not re.fullmatch(r"[A-Za-z0-9_-]{22}", body["before"])):
                    raise ValueError
                data = self.app.ip_quality.history.page(body.get("before"), basic=basic)
            elif path == "/api/ip-recall":
                if set(body) != {"handles"}:
                    raise ValueError
                data = {"reports": self.app.ip_quality.recall(body["handles"])}
            elif path == "/api/ip-observe":
                data = {"observation": self.app.ip_quality.observe(body)}
            else:
                if ("ip" not in body or body.keys() - {"ip", "observation", "source"}
                        or any(not isinstance(v, str) for v in body.values())):
                    raise ValueError
                data = {"report": self.app.ip_quality.query(**body)}
        except (sqlite3.Error, OSError):
            self._send_json(503, {"ok": False, "error": "暂时无法读取本机 IP 报告"})
            return
        except (ValueError, RecursionError):
            self._send_json(400, {"ok": False, "error": "IP 检测请求无效"})
            return
        except ip_quality.QualityError as exc:
            self._send_json(exc.status, {"ok": False, "error": str(exc)})
            return
        self._send_json(200, {"ok": True, **data})

    def _site_diagnostics(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if (not 0 < length <= 4096 or self.headers.get_content_type() != "application/json"
                    or self.headers.get("Transfer-Encoding")):
                raise ValueError
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict) or not isinstance(body.get("action"), str):
                raise ValueError
            action = body.pop("action")
            if action == "settings" and set(body) == {"enabled", "interval_minutes"}:
                result = self.app.site_diagnostics.update_settings(body["enabled"], body["interval_minutes"])
            elif action == "add" and set(body) == {"name", "url", "auto"}:
                result = self.app.site_diagnostics.add_site(body["name"], body["url"], body["auto"])
            elif action == "set_auto" and set(body) == {"id", "auto"}:
                result = self.app.site_diagnostics.set_auto(body["id"], body["auto"])
            elif action == "remove" and set(body) == {"id"}:
                result = self.app.site_diagnostics.remove_site(body["id"])
            else:
                raise ValueError("网站巡检请求无效")
        except (ValueError, TypeError, RecursionError) as exc:
            self._send_json(400, {"ok": False, "error": str(exc) if isinstance(exc, ValueError) and str(exc)
                                  else "网站巡检请求无效"})
        except (sqlite3.Error, OSError):
            self._send_json(503, {"ok": False, "error": "网站巡检数据暂不可用"})
        else:
            self._send_json(200, result)

    def _action(self, path: str) -> None:
        fields = {"/api/probe": {"node", "kind"}, "/api/diagnose": {"kind"},
                  "/api/import": {"id", "label", "profile"}}
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(length))
            version = None
            if path == "/api/probe" and isinstance(body, dict) and "version" in body:
                version = body.pop("version")
                if not isinstance(version, str) or not re.fullmatch(r"[0-9a-f]{64}", version):
                    raise ValueError
            if not isinstance(body, dict) or set(body) != fields[path]:
                raise ValueError
            lock = self.app.import_lock if path == "/api/import" else self.app.probes
            if not lock.acquire(blocking=False):
                self._send_json(409, {"ok": False, "error": "已有任务运行中，请稍后重试"})
                return
            try:
                if path == "/api/import":
                    result = self.app.imports.named(body["id"], body["label"], body["profile"])
                else:
                    if path == "/api/probe" and not isinstance(body["node"], str):
                        raise ValueError
                    result = self.app.manual_probe(body.get("node"), body["kind"], version)
                    if result is None:
                        self._send_json(409, {"ok": False, "error": "同一目标正在检测，请稍后重试"})
                        return
            finally:
                lock.release()
        except ProfileChanged:
            self._send_json(412, {"ok": False, "error": "订阅配置已变化或不可用，请刷新后重测"})
        except importer.ImportIssue as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except (RecursionError, ValueError, TypeError, OSError, yaml.YAMLError):
            self._send_json(400, {"ok": False, "error": "请求无效或本地配置不可用"})
        else:
            self._send_json(200, result)

    def _source_action(self, action, body):
        if action == "routes" and not body:
            with self.app.store.lock:
                cfg = self.app.config
                routes = fetch_routes.catalog(cfg, load_sources(cfg), self.app.store.load_source_cache)
            return {"ok": True, "nodes": [r.display for r in routes.values()]}
        source = body.get("source")
        if not isinstance(source, str) or not source:
            raise ValueError
        manager = self.app.refresher
        if action == "cached" and set(body) == {"source"}:
            with self.app.store.lock:
                state, _, _ = manager.inventory(source)
                cache = self.app.store.load_source_cache(source)
                nodes = subscriptions.cached_nodes(cache)
                return {"ok": True, "at": state["sources"].get(source, {}).get("last_success_at"),
                        "nodes": [{"name": n.original_name, "protocol": n.protocol, "region": n.region}
                                  for n in nodes if n.source_id == source]}
        if action == "impact" and set(body) == {"source"}:
            return {"ok": True, **manager.remove(source)}
        revision = body.get("revision")
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{64}", revision):
            raise ValueError
        if action == "remove" and set(body) == {"source", "revision"}:
            with tg_channel.dispatch:
                return {"ok": True, **manager.remove(source, revision)}
        if action == "matching" and set(body) == {"source", "revision", "strategy"}:
            if not manager.save_matching(source, revision, body["strategy"]):
                raise Conflict("正在更新聚合订阅，请稍后保存")
            return {"ok": True}
        if action == "reset" and set(body) == {"source", "revision", "rule"}:
            if not manager.save_reset_rule(source, revision, body["rule"]):
                raise Conflict("正在更新聚合订阅，请稍后保存")
            return {"ok": True}
        if action == "mode" and set(body) == {"source", "mode", "refresh", "revision"}:
            result = manager.request(only=source, change={k: body[k] for k in ("mode", "revision", "refresh")})
            if result is None:
                raise Conflict("正在更新聚合订阅，请稍后保存")
            return {"ok": True, **result}
        raise ValueError

    def _onboarding(self, path):
        if (self.client_address[0] not in ("127.0.0.1", "::1") or not self._auth_ui()
                or self.headers.get("Origin") != "http://" + self.headers.get("Host", "")
                or self.headers.get_content_type() != "application/json"):
            self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        try:
            limit = 6 * 1024 * 1024 if path.endswith("/preview") else 256 * 1024
            if path.startswith("/api/telegram/"):
                limit = 4096
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= limit:
                raise importer.ImportIssue("请求为空或过大，请减少粘贴内容")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
            action = path.split("/")[-1]
            if path.startswith("/api/telegram/"):
                result = {"ok": True, **self.app.telegram.action(action, body)}
            elif path.startswith("/api/setup/"):
                if action == "finish" and not body:
                    self.app.store.update(lambda state: state.update(setup_done=True))
                    result = {"ok": True}
                else:
                    result = self.app.setup.action(action, body)
            elif path.startswith("/api/sources/"):
                result = self._source_action(action, body)
            elif action == "profiles" and not body:
                updates = {}
                saved = {s["url"] for s in load_sources(self.app.config)}
                result = {"ok": True, "batch": True, "profiles": [
                    {"uid": uid, "name": name, "imported": url in saved, "updated": updates.get(uid)}
                    for uid, (name, url) in importer.profiles(self.app.config, updates=updates).items()
                ]}
            elif not self.app.import_lock.acquire(blocking=False):
                self._send_json(409, {"ok": False, "error": "正在处理订阅，请稍后再试"})
                return
            else:
                try:
                    if action == "preview":
                        result = self.app.imports.preview(body)
                    elif action == "commit" and set(body) - {"remember", "confirm_pins"} == {"ticket", "selected", "future"}:
                        result = self.app.imports.commit(**body)
                    elif action == "discard" and set(body) == {"ticket"}:
                        self.app.imports.sessions.pop(body["ticket"], None)
                        result = {"ok": True}
                    else:
                        raise ValueError
                finally:
                    self.app.import_lock.release()
        except (Conflict, PairError, BotError) as exc:
            self._send_json(409, {"ok": False, "error": str(exc)})
        except importer.InvalidSelection as exc:
            self._send_json(400, {"ok": False, "error": str(exc), "invalid_ref": exc.ref})
        except importer.ImportIssue as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except (TypeError, ValueError, RecursionError, KeyError, yaml.YAMLError):
            self._send_json(400, {"ok": False, "error": "请求参数或本地配置无效"})
        except Exception as exc:
            log.warning("Local action failed (%s)", type(exc).__name__)
            self._send_json(503, {"ok": False, "error": "操作未完成，请检查网络、应用签名或本地目录权限"})
        else:
            self._send_json(200, result)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in ("/api/settings/keys", "/api/settings/logs", "/api/settings/privacy", "/api/settings/exits"):
            self._settings(path, parsed.query, write=True)
            return
        if re.fullmatch(
            r"/api/(?:telegram/(?:contacts|bot|profile|begin|poll|cancel|link|manual|recipient|challenge|verify|"
            r"preview|save|test|pause|remove|disconnect)|imports/(?:preview|commit|profiles|discard)|"
            r"sources/(?:routes|mode|matching|reset|cached|impact|remove)|setup/(?:finish|status|detect|release|install|cancel|copy|connect))", path
        ):
            self._onboarding(path)
            return
        actions = ("/api/probe", "/api/diagnose", "/api/import")
        usage = ("/api/usage/settings", "/api/usage/clear")
        reminders = ("/api/reminders/settings", "/api/reminders/test", "/api/reminders/preview")
        if path not in (*usage, *reminders, "/api/refresh", "/api/check", "/api/site-diagnostics",
                        *IP_POST_LIMITS, *actions):
            self._send_text(404, "not found")
            return
        if not self._check_origin() or not self._auth_ui():
            self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        if path == "/api/site-diagnostics":
            self._site_diagnostics()
            return
        if path in reminders:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 512 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
                with tg_channel.dispatch:
                    result = self.app.reminders.change(path.rsplit("/", 1)[1], body)
            except Conflict as exc:
                self._send_json(409, {"ok": False, "error": str(exc)})
            except (ValueError, RecursionError):
                self._send_json(400, {"ok": False, "error": "请检查提醒开关、提前天数和剩余比例"})
            except (sqlite3.Error, OSError, OverflowError):
                self._send_json(503, {"ok": False, "error": "提醒服务暂不可用"})
            else:
                self._send_json(200, {"ok": True, **result})
            return
        if path in usage:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 512 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
                result = self.app.usage.change(path.rsplit("/", 1)[1], body)
            except (ValueError, RecursionError):
                self._send_json(400, {"ok": False, "error": "统计设置无效"})
                return
            except (sqlite3.Error, OSError, OverflowError):
                self._send_json(503, {"ok": False, "error": "无法写入统计数据"})
                return
            self._send_json(200, result)
            return
        if path in actions:
            self._action(path)
            return
        if path in IP_POST_LIMITS:
            self._ip_quality(path)
            return
        if path == "/api/refresh":
            source = None
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= 2048:
                    raise ValueError
                if length:
                    body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                    if not isinstance(body, dict) or body.keys() - {"source"} or ("source" in body and not body["source"]):
                        raise ValueError
                    source = body.get("source")
            except Exception:
                self._send_json(400, {"ok": False, "error": "invalid json"})
                return
            if source is not None and (not isinstance(source, str) or source not in {s["id"] for s in load_sources(self.app.config) if s.get("kind") != "manual"}):
                self._send_json(400, {"ok": False, "error": "unknown source"})
                return
            result = self.app.refresher.request(only=source)
            if result:
                self._send_json(202, {"ok": True, "started": True, **result})
            else:
                job = self.app.refresher.job()
                if job and job["only"] == source:
                    self._send_json(202, {"ok": True, "started": False, "ticket": job["id"]})
                else:
                    self._send_json(409, {"ok": False, "error": "正在更新其他订阅，请稍后再试"})
            return
        started = self.app.check_async()
        self._send_json(202 if started else 409, {"ok": True, "started": started})


class Server(ThreadingHTTPServer):
    # The browser requests dashboard modules and styles concurrently on a cold load.
    request_queue_size = 32
    daemon_threads = True
    allow_reuse_address = True


def make_server(config: dict, store: StateStore, refresher: RefreshManager, *, logs=None) -> Server:
    app = SignalLoftApp(config, store, refresher, logs=logs)
    server = Server((config["server"]["host"], int(config["server"]["port"])), Handler)
    server.app = app  # type: ignore[attr-defined]
    try:
        app.ip_quality.key_store.initialize()
    except (sqlite3.Error, OSError):
        log.error("IP credential storage unavailable")
    try:
        app.reminders.initialize()
    except (sqlite3.Error, OSError):
        log.error("subscription reminders storage unavailable")
    return server
