from __future__ import annotations

from contextlib import closing
import hashlib
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import yaml

from . import build, util
from .config import cache_dir, current_profile_path, history_db_path, state_path


class ProfileChanged(ValueError):
    """A probe cannot be attributed to the requested publication."""


def default_state() -> dict[str, Any]:
    return {
        "version": 1,
        "generated_at": None,
        "profile_hash": None,
        "sources": {},
        "profile": {},
        "clash": {"last_served_at": None, "last_served_hash": None},
        "check": {},
        "alerts": {},
        "rulesets": {},
        "rules_mtime": None,
        "base_mtime": None,
        "last_build_at": None,
        "last_error": "",
    }


class StateStore:
    def __init__(self, config: dict):
        self.config = config
        self.path = state_path(config)
        self.lock = threading.RLock()
        # The scheduler and the dashboard share one monitor in this service.
        self.check_lock = threading.Lock()
        self._state = self._load()
        self._legacy_names = (None, {}, ())

    def probe_context(self, name: str, expected: str | None = None):
        """Read only per-probe evidence, without copying state or reparsing the publication."""
        with self.lock:
            version = self.probe_version(name, expected)
            index = self._state.get("usage_index")
            if not index:
                return version, self._legacy_names[2], self._legacy_names[1][name]
            protocols = index.get("protocols", {})
            groups = index.get("groups", [])
            if not isinstance(protocols, dict) or not isinstance(groups, list):
                raise ProfileChanged
            return version, tuple(groups), protocols.get(name)

    def probe_version(self, name: str, expected: str | None = None) -> str:
        # Publication replaces the file and state under this same lock. Never
        # keep the lock during a controller request or trust a shortened UI hash.
        with self.lock:
            try:
                with current_profile_path(self.config).open("rb") as stream:
                    raw = stream.read(build.MAX_PROFILE_BYTES + 1)
                if len(raw) > build.MAX_PROFILE_BYTES:
                    raise ProfileChanged
            except OSError as exc:
                raise ProfileChanged from exc
            version = hashlib.sha256(raw).hexdigest()
            published = self._state.get("profile_hash")
            if (published and published != version) or (expected is not None and expected != version):
                raise ProfileChanged
            # Only the current publication is eligible. The meter merges in
            # previously served nodes to attribute old connections.
            index = self._state.get("usage_index")
            if index:
                if (published != version or not isinstance(index, dict) or index.get("hash") != version
                        or not isinstance(index.get("owners"), dict)):
                    raise ProfileChanged
                names = index["owners"]
            else:
                # Older installations may not have a published index yet.
                if version != self._legacy_names[0]:
                    try:
                        doc = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
                        nodes = doc["proxies"]
                        if not isinstance(nodes, list):
                            raise ValueError
                        names = {node["name"]: node.get("type") for node in nodes}
                        groups = tuple(g["name"] for g in doc.get("proxy-groups", []))
                    except (yaml.YAMLError, TypeError, KeyError, ValueError) as exc:
                        raise ProfileChanged from exc
                    self._legacy_names = (version, names, groups)
                names = self._legacy_names[1]
            if name not in names:
                raise ValueError
            return version

    def _load(self) -> dict[str, Any]:
        data = util.read_json(self.path, None)
        if not isinstance(data, dict):
            return default_state()
        base = default_state()
        base.update(data)
        return base

    @property
    def state(self) -> dict[str, Any]:
        with self.lock:
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def replace(self, state: dict[str, Any]) -> None:
        with self.lock:
            util.atomic_write_json(self.path, state, mode=0o600)
            self._state = state

    def update(self, mutator) -> dict[str, Any]:
        with self.lock:
            mutator(self._state)
            util.atomic_write_json(self.path, self._state, mode=0o600)
            return json.loads(json.dumps(self._state, ensure_ascii=False))

    def mark_served(self, profile_hash: str | None) -> None:
        def mutate(s: dict[str, Any]) -> None:
            s.setdefault("clash", {})
            s["clash"]["last_served_at"] = util.iso()
            s["clash"]["last_served_hash"] = profile_hash
            if profile_hash and (s.get("usage_index") or {}).get("hash") == profile_hash:
                s["served_usage_index"] = s["usage_index"]
        self.update(mutate)

    def source_cache_path(self, source_id: str) -> Path:
        return cache_dir(self.config) / f"{source_id}.json"

    def load_source_cache(self, source_id: str) -> dict[str, Any] | None:
        data = util.read_json(self.source_cache_path(source_id), None)
        if not isinstance(data, dict):
            return None
        if not isinstance(data.get("nodes"), list):
            return None
        return data

    def save_source_cache(self, source_id: str, data: dict[str, Any]) -> None:
        util.atomic_write_json(self.source_cache_path(source_id), data, mode=0o600)

    def add_usage_history(self, source_id: str, usage: dict[str, Any], nodes: int, ok: bool, error: str = "") -> None:
        try:
            with closing(sqlite3.connect(str(history_db_path(self.config)), timeout=10)) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS source_usage ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, source_id TEXT, upload INTEGER, "
                    "download INTEGER, total INTEGER, expire INTEGER, nodes INTEGER, ok INTEGER, error TEXT)"
                )
                db.execute(
                    "INSERT INTO source_usage(ts, source_id, upload, download, total, expire, nodes, ok, error) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        util.iso(), source_id, usage.get("upload"), usage.get("download"),
                        usage.get("total"), usage.get("expire"), nodes, 1 if ok else 0, error[:500],
                    ),
                )
                db.execute("DELETE FROM source_usage WHERE ts < datetime('now', '-90 days')")
        except Exception:
            pass

    def add_check_history(self, result: dict[str, Any]) -> None:
        try:
            with closing(sqlite3.connect(str(history_db_path(self.config)), timeout=10)) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS checks ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, ok INTEGER, node TEXT, source TEXT, "
                    "ip TEXT, country TEXT, issues TEXT, services TEXT, detail TEXT)"
                )
                db.execute(
                    "INSERT INTO checks(ts, ok, node, source, ip, country, issues, services, detail) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        util.iso(), 1 if result.get("ok") else 0, result.get("node", ""),
                        result.get("source", ""), result.get("ip", ""), result.get("country", ""),
                        json.dumps(result.get("issues", []), ensure_ascii=False),
                        json.dumps(result.get("services", []), ensure_ascii=False),
                        json.dumps({**result.get("detail", {}),
                                    "profile_version": result.get("profile_version"),
                                    "reference_only": bool(result.get("reference_only"))}, ensure_ascii=False),
                    ),
                )
                db.execute("DELETE FROM checks WHERE ts < datetime('now', '-90 days')")
        except Exception:
            pass

    def check_history(self, limit: int = 10) -> list[dict[str, Any]]:
        try:
            path = history_db_path(self.config)
            if not path.exists():
                return []
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
                db.row_factory = sqlite3.Row
                rows = db.execute(
                    "SELECT ts, ok, node, source, ip, country, issues, services, detail FROM checks ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            out = []
            for row in rows:
                detail = json.loads(row["detail"] or "{}")
                if not isinstance(detail, dict):
                    detail = {}
                out.append({
                    "ts": row["ts"], "ok": bool(row["ok"]), "node": row["node"],
                    "source": row["source"], "ip": row["ip"], "country": row["country"],
                    "issues": json.loads(row["issues"] or "[]"),
                    "services": json.loads(row["services"] or "[]"),
                    "reference_only": bool(detail.get("reference_only")),
                    "profile_version": detail.get("profile_version"),
                })
            return out
        except Exception:
            return []
