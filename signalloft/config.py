from __future__ import annotations

import logging
import os
import secrets
import tempfile
from collections.abc import Collection
from pathlib import Path
from typing import Any

import yaml

from . import local
from .formats import FormatError

APP_NAME = "signalloft"
DEFAULT_UNIX_SOCKET = f"/var/run/clash-verge-service/users/{os.getuid()}/verge-mihomo.sock"
DEFAULT_MIXED_PORT = 7897
PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_DIR = Path.home() / "Library" / "Application Support" / APP_NAME
DEFAULT_RULES = PROJECT_DIR / "rules.yaml"
DEFAULT_BASE = PROJECT_DIR / "base.yaml"
DEFAULT_LOG = Path.home() / "Library" / "Logs" / f"{APP_NAME}.log"
AI_GROUP = "🤖 AI"
GOOGLE_GROUP = "🔍 Google"
LEGACY_AI_GROUP = "🤖 AI / Google"


def service_groups(clash: dict, published: Collection[str]) -> tuple[str, str]:
    """Resolve defaults against the published template, including pre-split profiles."""
    ai = clash.get("ai_group", AI_GROUP)
    if ai in (AI_GROUP, LEGACY_AI_GROUP):
        ai = LEGACY_AI_GROUP if LEGACY_AI_GROUP in published and AI_GROUP not in published else AI_GROUP
    # Older private templates could rename their single combined group.
    combined = ai in published and ai != AI_GROUP and GOOGLE_GROUP not in published
    return ai, clash.get("google_group", ai if combined else GOOGLE_GROUP)


def load_yaml(path: Path | str) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return os.path.expanduser(value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


def initialize(path: Path | str | None) -> bool:
    """Create a first-run configuration once. Never replace a broken installation."""
    target = Path(path or DEFAULT_STATE_DIR / "config.yaml").expanduser().absolute()
    if target.exists() or target.is_symlink():
        return False
    root = target.parent
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any((root / name).exists() for name in
           ("current.yaml", "history.db", "ip-keys.db", "state.json", "cache", "sources.d", ".publishing")):
        raise ValueError("检测到已有数据但缺少配置，请恢复原 config.yaml")
    cfg = {
        "server": {"host": "127.0.0.1", "port": 7910, "sub_token": secrets.token_urlsafe(32),
                   "ui_token": secrets.token_urlsafe(32)},
        "sources": [], "onboarding": True, "refresh_hours": 6, "ai": {"preferred": None},
        "tg": {"enabled": False}, "monitor": {"enabled": False},
        "clash": {"unix_socket": DEFAULT_UNIX_SOCKET},
        "paths": {"state_dir": str(root), "log": str(DEFAULT_LOG if root == DEFAULT_STATE_DIR else root / "service.log")},
        "rulesets": [{"name": "ai-" + name.lower(), "interval_hours": 24,
                      "url": f"https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/{name}/{name}.yaml"}
                     for name in ("OpenAI", "Claude", "Gemini", "Copilot")],
    }
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root) as temp:
        yaml.safe_dump(cfg, temp, allow_unicode=True, sort_keys=False)
        temp.flush()
        os.fsync(temp.fileno())
        try:
            os.link(temp.name, target)
        except FileExistsError:
            return False
    return True


def mixed_port(config: dict) -> int | None:
    """An invalid explicit setting must not send traffic to a different listener."""
    port = config.get("clash", {}).get("mixed_port", DEFAULT_MIXED_PORT)
    return port if type(port) is int and 0 < port <= 65535 else None


def load_config(path: Path | str | None = None) -> dict:
    if path is None:
        path = DEFAULT_STATE_DIR / "config.yaml"
    path = Path(path).expanduser()
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict):
        raise ValueError("config must be a mapping")
    raw = _expand(raw)
    # Keep alternate instances separate from the default machine settings.
    root = PROJECT_DIR if path.absolute() == DEFAULT_STATE_DIR / "config.yaml" else path.parent
    raw["local"] = local.load(root / ".local" / "settings.yaml")

    server = raw.setdefault("server", {})
    server.setdefault("host", "127.0.0.1")
    server.setdefault("port", 7910)
    if not server.get("sub_token") or not server.get("ui_token"):
        raise ValueError("server.sub_token and server.ui_token are required")

    raw.setdefault("fetch_proxy", "http://127.0.0.1:7897")
    raw.setdefault("refresh_hours", 6)
    raw.setdefault("sources", [])
    raw.setdefault("rulesets", [])
    for src in raw["sources"]:
        src.setdefault("refresh_hours", raw["refresh_hours"])
        src.setdefault("fetch_order", ["direct", "proxy"])
        if not src.get("id") or not src.get("label") or not src.get("url"):
            raise ValueError("each source needs id, label and url")

    clash = raw.setdefault("clash", {})
    clash.setdefault("api", "http://127.0.0.1:9097")
    clash["mixed_port"] = mixed_port(raw)
    if clash["mixed_port"] is None:
        logging.getLogger(__name__).warning("clash.mixed_port 必须为 1–65535 的整数，已停用日常代理检测和端口匹配")
    clash.setdefault("secret", "")
    clash.setdefault("binary", "/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo")
    clash.setdefault("data_dir", str(Path.home() / "Library/Application Support/io.github.clash-verge-rev.clash-verge-rev"))
    clash.setdefault("ai_group", AI_GROUP)

    ai = raw.setdefault("ai", {})
    ai.setdefault("preferred", None)
    ai.setdefault("max_auto_multiplier", 1)

    tg = raw.setdefault("tg", {})
    tg.setdefault("enabled", bool(tg.get("env_file")))

    monitor = raw.setdefault("monitor", {})
    monitor.setdefault("schedule", "09:00")
    monitor.setdefault("stale_hours", 20)
    monitor.setdefault("alert_repeat_hours", 24)
    monitor.setdefault("retry_delay_seconds", 5)

    paths = raw.setdefault("paths", {})
    paths.setdefault("rules", str(DEFAULT_RULES))
    paths.setdefault("base", str(DEFAULT_BASE))
    paths.setdefault("state_dir", str(DEFAULT_STATE_DIR))
    paths.setdefault("sources_dir", str(Path(paths["state_dir"]) / "sources.d"))
    paths.setdefault("log", str(DEFAULT_LOG))
    paths.setdefault("profile_name", "本机聚合")

    raw["_config_path"] = str(path)
    return raw


def state_dir(config: dict) -> Path:
    path = Path(config["paths"]["state_dir"]).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir(config: dict) -> Path:
    path = state_dir(config) / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def current_profile_path(config: dict) -> Path:
    return state_dir(config) / "current.yaml"


def state_path(config: dict) -> Path:
    return state_dir(config) / "state.json"


def history_db_path(config: dict) -> Path:
    return state_dir(config) / "history.db"


class SourceInventoryError(FormatError):
    """The source list cannot be safely used to replace the last publication."""


def load_sources(config: dict, *, required=None) -> list[dict]:
    """Best-effort listing for display. Pass published IDs (even an empty set) for strict writes."""
    out: list[dict] = []
    seen: set[str] = set()
    log = logging.getLogger("signalloft.config")

    def invalid(reason: str) -> None:
        if required is not None:
            raise SourceInventoryError(f"来源配置{reason}，请检查 config.yaml 和 sources.d，已保留原聚合")
        log.warning("来源配置%s，已跳过此项", reason)

    def add(src: Any) -> None:
        if not isinstance(src, dict):
            invalid("格式错误")
            return
        sid = str(src.get("id") or "").strip()
        label = str(src.get("label") or "").strip()
        url = str(src.get("url") or "").strip()
        if (not sid or "/" in sid or "\x00" in sid or not label
                or not all(isinstance(src.get(k, ""), str) for k in ("id", "label", "url"))
                or (not url and src.get("kind") != "manual")
                or (src.get("kind") == "manual" and not isinstance(src.get("items"), list))):
            invalid("不完整")
            return
        if sid in seen:
            invalid("存在重复 ID")
            return
        item = dict(src)
        item["id"] = sid
        item["label"] = label
        item["url"] = url
        item.setdefault("refresh_hours", config.get("refresh_hours", 6))
        item.setdefault("fetch_order", ["direct", "proxy"])
        out.append(item)
        seen.add(sid)

    for src in config.get("sources", []) or []:
        add(src)
    sources_dir = Path(config.get("paths", {}).get("sources_dir") or (state_dir(config) / "sources.d"))
    try:
        files = sorted(p for p in sources_dir.iterdir() if p.suffix in (".yaml", ".yml"))
    except FileNotFoundError:
        files = []
    except OSError:
        invalid("目录无法读取")
        files = []
    for path in files:
        try:
            data = load_yaml(path)
        except (OSError, UnicodeError, yaml.YAMLError, ValueError, RecursionError):
            invalid("文件无法读取")
            continue
        add(data)
    if required is not None:
        removed = config.get("removed_source_ids", [])
        if not isinstance(removed, list) or not all(isinstance(s, str) for s in removed):
            invalid("中的 removed_source_ids 无效")
        missing = set(required) - seen - set(removed)
        if missing:
            invalid(f"缺少 {len(missing)} 个已发布来源")
    return out
