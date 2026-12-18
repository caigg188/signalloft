from __future__ import annotations

import concurrent.futures
import datetime as dt
import threading
import urllib.request
from pathlib import Path
from typing import Any

import yaml

from . import build, util
from .config import PROJECT_DIR, state_dir
from .formats import FormatError, NodeLoader
from .subscriptions import local_proxy

UA = "clash-verge/v2.4.4"


def rule_set_file_path(config: dict, name: str) -> Path:
    return state_dir(config) / "rulesets" / f"{name}.yaml"


BUNDLED = {"ai-" + item.lower(): PROJECT_DIR / "data" / "ai-mirrors" / f"{item}.yaml"
           for item in ("OpenAI", "Claude", "Gemini", "Copilot")}


def available_ruleset(config: dict, name: str) -> Path | None:
    if name not in BUNDLED and not any(r["name"] == name for r in ruleset_list(config)):
        return None
    mirror = rule_set_file_path(config, name)
    if mirror.is_file() and not mirror.is_symlink():
        return mirror
    return BUNDLED.get(name)


def ruleset_list(config: dict) -> list[dict[str, Any]]:
    out = []
    for item in config.get("rulesets", []) or []:
        if isinstance(item, dict) and item.get("name") and item.get("url"):
            out.append(item)
    return out


def validate_ruleset(text: str, clash: dict | None = None) -> tuple[int, str]:
    try:
        # Share the subscription loader's duplicate-key, alias and depth limits.
        data = yaml.load(text, Loader=NodeLoader)
    except (yaml.YAMLError, FormatError, RecursionError):
        return 0, "规则集 YAML 格式无效"
    if not isinstance(data, dict):
        return 0, "rule-set 顶层不是 mapping"
    payload = data.get("payload")
    if not isinstance(payload, list) or not payload:
        return 0, "rule-set 缺少非空 payload"
    for line in payload:
        if not isinstance(line, str) or not line.strip() or any(c in line for c in "\r\n\0"):
            return 0, "payload 含非字符串项"
        parts = line.split(",", 2)
        if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
            return 0, "规则集含无效条目"
    if clash is not None:
        profile = {
            "rule-providers": {"candidate": {"type": "inline", "behavior": "classical", "payload": payload}},
            "rules": ["RULE-SET,candidate,DIRECT", "MATCH,DIRECT"],
        }
        ok, _ = build.validate_profile_text(build.dump_profile(profile), clash.get("binary", ""), clash.get("data_dir"))
        if not ok:
            return 0, "规则集未通过 Mihomo 校验"
    return len(payload), ""


def fetch_ruleset(url: str, fetch_proxy: str, timeout: int = 30, max_bytes: int = 5 * 1024 * 1024) -> str:
    local_proxy(fetch_proxy)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "Accept": "text/yaml,text/plain,*/*;q=0.8", "Accept-Encoding": "identity"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": fetch_proxy, "https": fetch_proxy}))
    with opener.open(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise FormatError(f"规则集拉取失败，HTTP {resp.status}")
        length = resp.headers.get("Content-Length")
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise FormatError("规则集超过体积限制")
        if length is not None and (not length.isdecimal() or int(length) != len(data)):
            raise FormatError("规则集下载长度不符")
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise FormatError("规则集不是有效的 UTF-8") from None


class RuleSetManager:
    def __init__(self, config: dict, store):
        self.config = config
        self.store = store
        self._lock = threading.Lock()
        self._thread_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def _state_entry(self, state: dict[str, Any], name: str) -> dict[str, Any]:
        return (state.get("rulesets") or {}).get(name) or {}

    def due(self) -> bool:
        state = self.store.state
        now = util.now()
        for rs in ruleset_list(self.config):
            name = rs["name"]
            entry = self._state_entry(state, name)
            last = util.parse_iso(entry.get("last_attempt_at"))
            if last is None:
                return True
            interval = float(rs.get("interval_hours", 24)) if entry.get("ok") else 1.0
            if now - last >= dt.timedelta(hours=interval):
                return True
        return False

    def start(self, force: bool = False) -> bool:
        with self._thread_lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._thread = threading.Thread(target=self._thread_main, args=(force,), daemon=True)
            self._thread.start()
            return True

    def _thread_main(self, force: bool) -> None:
        try:
            self.refresh(force=force)
        except Exception:
            pass

    def refresh(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            self._running = True
            try:
                return self._refresh_locked(force)
            finally:
                self._running = False

    def _refresh_locked(self, force: bool) -> dict[str, Any]:
        cfg = self.config
        state = self.store.state
        rulesets = ruleset_list(cfg)
        now_iso = util.iso()
        existing = state.get("rulesets") or {}
        pending = []
        for rs in rulesets:
            name = rs["name"]
            entry = existing.get(name) or {}
            last = util.parse_iso(entry.get("last_attempt_at"))
            interval = float(rs.get("interval_hours", 24)) if entry.get("ok") else 1.0
            due = force or last is None or util.now() - last >= dt.timedelta(hours=interval)
            if due:
                pending.append(rs)
        if not pending:
            return {"ok": True, "refreshed": 0, "state": state}

        state = self.store.state
        existing = state.get("rulesets") or {}
        results: dict[str, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(pending))) as pool:
            futures = {rs["name"]: pool.submit(fetch_ruleset, rs["url"], cfg.get("fetch_proxy", "http://127.0.0.1:7897")) for rs in pending}
            for name, fut in futures.items():
                try:
                    text = fut.result()
                    count, err = validate_ruleset(text, cfg.get("clash") or {})
                    if err:
                        results[name] = {"ok": False, "error": err}
                    else:
                        path = rule_set_file_path(cfg, name)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        util.atomic_write_text(path, text, mode=0o600)
                        results[name] = {"ok": True, "count": count, "sha256": util.sha256_text(text), "error": ""}
                except FormatError as exc:
                    results[name] = {"ok": False, "error": str(exc)}
                except Exception:
                    results[name] = {"ok": False, "error": "规则集拉取或保存失败，请检查代理、链接和目录权限"}

        def mutate(s: dict[str, Any]) -> None:
            rs_state = s.setdefault("rulesets", {})
            for rs in rulesets:
                name = rs["name"]
                old = dict(rs_state.get(name) or {})
                if name in results:
                    r = results[name]
                    old["last_attempt_at"] = now_iso
                    old["ok"] = bool(r.get("ok"))
                    old["error"] = r.get("error", "")
                    if r.get("ok"):
                        old["stale"] = False
                        old["count"] = r.get("count", 0)
                        old["sha256"] = r.get("sha256", "")
                        old["last_success_at"] = now_iso
                        old["next_refresh_at"] = util.iso(util.now() + dt.timedelta(hours=float(rs.get("interval_hours", 24))))
                    else:
                        old["stale"] = rule_set_file_path(cfg, name).exists()
                        old["next_refresh_at"] = util.iso(util.now() + dt.timedelta(hours=1))
                else:
                    old.setdefault("ok", rule_set_file_path(cfg, name).exists())
                    old.setdefault("error", "")
                    old.setdefault("stale", False)
                old["name"] = name
                rs_state[name] = old
            s["rulesets"] = rs_state
        self.store.update(mutate)
        return {"ok": True, "refreshed": len(results), "results": results}


def rule_set_status(config: dict, store) -> list[dict[str, Any]]:
    state = store.state
    out = []
    for rs in ruleset_list(config):
        name = rs["name"]
        entry = (state.get("rulesets") or {}).get(name) or {}
        path = available_ruleset(config, name)
        bundled = bool(path and path == BUNDLED.get(name) and path.exists())
        count = validate_ruleset(path.read_text(encoding="utf-8"))[0] if bundled else entry.get("count", 0)
        out.append({
            "name": name, "bundled": bundled,
            "ok": bool(entry.get("ok", rule_set_file_path(config, name).exists())),
            "stale": bool(entry.get("stale", False)),
            "error": entry.get("error", ""),
            "count": int(count or 0),
            "last_success_at": entry.get("last_success_at"),
            "last_attempt_at": entry.get("last_attempt_at"),
            "next_refresh_at": entry.get("next_refresh_at"),
        })
    return out
