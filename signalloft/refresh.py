from __future__ import annotations

import copy
import datetime as dt
import json
import logging
import secrets
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import build, fetch_routes, google_auto, publication, quota, rotation, sources, subscriptions, tg_channel, util, verge
from .config import SourceInventoryError, current_profile_path, load_sources
from .formats import FormatError
from .regions import REGION_VERSION
from .rulesets import available_ruleset
from .state import StateStore
from .usage_meter import published_index


class RefreshManager:
    def __init__(self, config: dict, store: StateStore):
        self.config = config
        self.store = store
        self._lock = threading.Lock()
        self._thread_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = False
        self._jobs = {}
        self._active = None

    @property
    def running(self) -> bool:
        return self._running

    def start(self, force=False, reason="manual", only=None):
        return self.request(force, reason, only) is not None

    def job(self, ticket=None):
        with self._thread_lock:
            return copy.deepcopy(self._jobs.get(ticket or self._active))

    def request(self, force=True, reason="manual", only=None, change=None):
        # Reserve the same writer as imports and removals before acknowledging a click.
        if not self._lock.acquire(blocking=False):
            return None
        submitted = False
        try:
            if change:
                self._save_order(only, **change)
                if not change["refresh"]:
                    return {"saved": True}
            self._running = True
            ticket = secrets.token_urlsafe(16)
            job = {"id": ticket, "only": only, "done": False, "rows": {}}
            with self._thread_lock:
                if len(self._jobs) >= 12:
                    self._jobs.pop(next(iter(self._jobs)))
                self._active = ticket
                self._jobs[ticket] = job
            self._thread = threading.Thread(target=self._thread_main, args=(force, reason, only, job), daemon=True)
            self._thread.start()
            submitted = True
            return {"ticket": ticket}
        finally:
            if not submitted:
                self._running = False
                with self._thread_lock:
                    self._active = None
                self._lock.release()

    def _progress(self, sid, stage):
        with self._thread_lock:
            if self._active:
                rows = self._jobs[self._active]["rows"]
                last = rows.get(sid, {}).get("stage")
                rows[sid] = {"stage": stage}
                if last in ("direct", "proxy", "node") and stage in ("direct", "proxy"):
                    rows[sid]["fallback"] = last

    def _thread_main(self, force, reason, only, job):
        error = ""
        try:
            result = self._refresh_locked(force, reason, only)
            error = result.get("error", "")
        except Exception as exc:
            error = f"刷新失败 ({type(exc).__name__})"
            self._record_error(error)
        finally:
            with self._thread_lock:
                job.update(done=True, error=error)
                self._active = None
            self._running = False
            self._lock.release()

    def _save_order(self, sid, mode, revision, refresh):
        if type(refresh) is not bool:
            raise ValueError
        self._edit_source(sid, revision, fetch_routes.settings(mode))

    def save_matching(self, sid, revision, strategy):
        """Settings may revoke approval. Only a reviewed import ticket can grant it."""
        if strategy not in ("smart", "strict"):
            raise ValueError
        if not self._lock.acquire(blocking=False):
            return False
        try:
            with self.store.lock:
                state, srcs, src = self.inventory(sid)
                if (revision != subscriptions.revision(srcs, state, sid) or src.get("kind") == "manual"
                        or not state.get("selections", {}).get(sid)):
                    raise FormatError("来源已变化或没有选择记录，请重新核对节点")

                def update(latest):
                    policy = latest["selections"][sid]
                    policy.pop("template_grant", None)
                    policy["strategy"] = strategy

                self.store.update(update)
            return True
        finally:
            self._lock.release()

    def save_reset_rule(self, sid, revision, rule):
        if not self._lock.acquire(blocking=False):
            return False
        try:
            self._edit_source(sid, revision, {"reset_rule": quota.validate(rule)})
            return True
        finally:
            self._lock.release()

    def _edit_source(self, sid, revision, changes):
        with self.store.lock:
            state, srcs, src = self.inventory(sid)
            if revision != subscriptions.revision(srcs, state, sid) or src.get("kind") == "manual":
                raise FormatError("来源已变化或不支持此操作，请刷新页面")
            if fetch_routes.pinned(changes):
                routes = fetch_routes.catalog(self.config, srcs, self.store.load_source_cache, for_sources=[changes])
                fetch_routes.require(changes, routes)
            edit = publication.plan_source_edit(self.config, src, changes)
            edit.write()
            edit.accept(self.config)

    def inventory(self, sid):
        state = self.store.state
        srcs = load_sources(self.config, required=state.get("profile", {}).get("sources", {}))
        src = next((row for row in srcs if row["id"] == sid), None)
        if not src:
            raise FormatError("来源不存在，请刷新页面")
        return state, srcs, src

    def remove(self, sid, revision=None):
        if not self._lock.acquire(blocking=False):
            raise FormatError("正在更新聚合订阅，请稍后再试")
        self._running = True
        try:
            if revision and self.store.state.get("removed") == [sid, revision]:
                return {"removed": True}
            state, srcs, src = self.inventory(sid)
            others = [s for s in srcs if s["id"] != sid]
            caches = {s["id"]: self.store.load_source_cache(s["id"]) for s in others}
            remaining_nodes = []
            for key, cache in caches.items():
                nodes = subscriptions.cached_nodes(cache)
                if not nodes or any(n.source_id != key for n in nodes):
                    raise FormatError("其他来源缓存缺失或不匹配，请先刷新")
                remaining_nodes.extend(nodes)
            templates = self._template_versions()
            version = util.sha256_text(json.dumps([
                subscriptions.revision(srcs, state, sid), sid, templates, state["sources"], caches
            ], sort_keys=True))
            count = len(remaining_nodes)
            if revision is None:
                rules = build.load_rules(Path(self.config["paths"]["rules"]))
                referenced = {g["name"] for g in rules["proxy-groups"] if isinstance(g, dict)
                              and g.get("include") == "source:" + sid}
                if remaining_nodes:
                    ai = self.config.get("ai", {})
                    healthy, _ = google_auto.for_publication(self.config, state, remaining_nodes)
                    after, _ = build.build_groups(remaining_nodes, rules, ai.get("preferred"),
                                                  float(ai.get("max_auto_multiplier", 1)), google_auto=healthy)
                    referenced.update(set(state.get("usage_index", {}).get("groups", []))
                                      - {g["name"] for g in after})
                return {"revision": version, "label": src["label"], "remaining": count,
                        "nodes": state.get("profile", {}).get("sources", {}).get(sid, 0),
                        "groups": sorted(referenced)}
            if revision != version:
                raise FormatError("删除影响已变化，请重新确认")
            if not count:
                raise FormatError("请添加其他可用来源后再删除")
            edit = publication.plan_source_edit(self.config, src)
            state["sources"].pop(sid, None)
            state.setdefault("selections", {}).pop(sid, None)
            state.update(templates, removed=[sid, revision], publication=secrets.token_urlsafe(24))
            self._build(state, others, caches, {}, templates, original=srcs, removal=edit)
            return {"removed": True}
        finally:
            self._running = False
            self._lock.release()

    def refresh(self, force: bool = False, reason: str = "manual", only: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._running = True
            try:
                return self._refresh_locked(force=force, reason=reason, only=only)
            finally:
                self._running = False

    def _record_error(self, message: str) -> None:
        def mutate(state: dict[str, Any]) -> None:
            state["last_error"] = message

        self.store.update(mutate)

    def _source_alert(self, state: dict[str, Any], source: dict[str, Any], success: bool) -> None:
        sid = source["id"]
        alerts = state.setdefault("alerts", {}).setdefault(sid, {"alerted": False, "last_alert_at": None})
        label = tg_channel.label(source.get("label", sid), "订阅 " + util.sha256_text(sid)[:6])
        info = state["sources"][sid]
        failures = int(info.get("consecutive_failures", 0))
        if (success and not alerts["alerted"] and not info.get("notify_at")) or (
                not success and failures < 2 and not info.get("needs_review")):
            return
        headline = "✅ 订阅刷新恢复" if success else f"⚠️ 订阅刷新连续失败 {failures} 次"
        if not success and info.get("needs_review"):
            headline = "⚠️ 订阅变更待确认"
        text = f"{headline}\n来源：{label}\n时间：{util.iso()}"
        if not success and info.get("needs_review"):
            review = info.get("review", {})
            reason = {
                "template": "连接参数批量变化", "pinned": "指定的拉取节点将失效",
                "parameters": "部分连接参数变化", "mismatch": "原选择未匹配",
                "key_changed": "选择密钥已更换", "shrink": "候选数量减少或过滤增加",
            }.get(info.get("incident", {}).get("code"), "需要重新核对来源")
            text += "\n" + reason
            if info.get("stale"):
                text += f"，保留上次 {info.get('nodes', 0)} 个节点"
            if review.get("suggested"):
                text += f"\n可沿用 {review['suggested']} 个，新增可选 {review['new']} 个"
        retries = []
        if tg_channel.alert(self.config, "refresh", sid, success, text, alerts["alerted"],
                            alerts.get("last_alert_at"), retries=retries, since=info.get("notify_since")):
            alerts.update(alerted=not success, last_alert_at=util.iso())

        def record(latest):
            latest.setdefault("alerts", {})[sid] = alerts
            row = latest.get("sources", {}).get(sid)
            if row is not None:
                if retries:
                    row["notify_at"] = min(retries)
                else:
                    row.pop("notify_at", None)

        self.store.update(record)

    def _finalize(self, state, src, *, retry=False):
        sid = src["id"]
        info = state["sources"][sid]
        if not retry:
            self._history(state, sid)
        if info.get("notify_at"):
            try:
                self._source_alert(state, src, info["ok"])
            except Exception:
                # Publication is already durable. Per-recipient receipts protect ambiguous sends.
                logging.getLogger(__name__).warning("Refresh notification deferred")

    def retry_notifications(self):
        # Only newly queued work. Never replay historical active flags on upgrade.
        if not self._lock.acquire(blocking=False):
            return
        try:
            state = self.store.state
            now = util.now().timestamp()
            due = {sid for sid, info in state["sources"].items() if 0 < info.get("notify_at", 0) <= now}
            if due:
                for src in load_sources(self.config):
                    if src["id"] in due:
                        self._finalize(state, src, retry=True)
        finally:
            self._lock.release()

    def _next_refresh(self, last_attempt: str | None, hours: float, ok: bool) -> str | None:
        parsed = util.parse_iso(last_attempt)
        if not parsed:
            return None
        delta = dt.timedelta(hours=hours if ok else 1)
        return util.iso(parsed + delta)

    def _cache(self, state, src, parsed, now, prior, *, manual=False):
        sid = src["id"]
        old = state["sources"].get(sid, {})
        subscriptions.stabilize_names(parsed["nodes"], prior, src.get("region_overrides"),
                                      parsed.get("rotated_names"))
        nodes = [sources.node_to_dict(n) for n in parsed["nodes"]]
        info = {
            "id": sid,
            "label": src["label"],
            "last_attempt_at": now,
            "ok": True,
            "stale": False,
            "error": "",
            "consecutive_failures": 0,
            "usage": parsed["usage"],
            "reset_date": parsed.get("reset_date"),
            "nodes": len(nodes),
            "regions": self._count_regions(nodes),
            "raw_count": parsed["raw_count"],
            "skipped": len(parsed["skipped"]),
            "skip_reasons": self._skip_reasons(parsed),
            "generation": state["sources"].get(sid, {}).get("generation", 0) + 1,
            "available": parsed.get("available", len(nodes)),
            "attempts": parsed.get("attempts", []),
            "changed": (not prior or prior.get("nodes") != nodes or prior.get("usage") != parsed["usage"]
                        or prior.get("reset_date") != parsed.get("reset_date")),
            "format": parsed.get("format", "Clash YAML"),
            "next_refresh_at": None
            if src.get("kind") == "manual"
            else self._next_refresh(
                now, float(src.get("refresh_hours", self.config.get("refresh_hours", 6))), True
            ),
        }
        if parsed.get("review"):
            info["review"] = parsed["review"]
        if old.get("incident"):
            info["incident"] = dict(old["incident"])
            if not info["incident"].get("resolved_at"):
                via = "manual" if manual else "template" if parsed.get("review", {}).get("auto") else "refresh"
                info["incident"].update(via=via, selected=len(nodes))
        if old.get("notify_at") or (old.get("ok") is False and state.get("alerts", {}).get(sid, {}).get("alerted")):
            info["notify_at"] = int(util.now().timestamp())
            if old.get("notify_since"):
                info["notify_since"] = old["notify_since"]
        state.setdefault("sources", {})[sid] = info
        return {
            "saved_at": now,
            "validated": True,
            **({"feed": rotation.binding(self.config, src)} if src.get("kind") != "manual" else {}),
            **({"rotation_evidence": parsed["rotation_evidence"]} if parsed.get("rotation_evidence") else {}),
            "usage": parsed["usage"],
            "reset_date": parsed.get("reset_date"),
            "nodes": nodes,
            "raw_count": parsed["raw_count"],
            "skipped": parsed["skipped"],
        }

    def _fetch(self, src, policy, cache, route, attempts, pins):
        proxy = self.config.get("fetch_proxy", "http://127.0.0.1:7897")
        if src.get("managed") and not policy:
            raise subscriptions.SelectionIssue("缺少选择记录，请重新选择节点", "unverified")
        if src.get("kind") == "manual":
            return subscriptions.apply(self.config, subscriptions.manual(src), policy, cache)
        if policy and not cache:
            raise subscriptions.SelectionIssue("缺少可核验的缓存，请重新选择节点", "unverified")
        result = subscriptions.fetch(src, proxy, lambda mode: self._progress(src["id"], mode),
                                     config=self.config, route=route)
        attempts.extend(result.attempts)
        if not result.ok:
            raise FormatError(result.error or "拉取失败，请检查代理或订阅")
        self._progress(src["id"], "validate")
        parsed = subscriptions.parse(src, result.body, result.headers)
        parsed["attempts"] = result.attempts
        return subscriptions.apply(self.config, parsed, policy, cache, source=src, pins=pins)

    @staticmethod
    def _skip_reasons(parsed):
        return dict(Counter(item["reason"] for item in parsed["skipped"]).most_common(5))

    def _failure(self, state, src, old, cache, now, message, attempts, parsed=None, code=None, review=None):
        sid = src["id"]
        interval = float(src.get("refresh_hours", self.config.get("refresh_hours", 6)))
        info = state["sources"][sid] = {
            **old, "attempts": attempts, "id": sid, "label": src["label"], "last_attempt_at": now,
            "last_failure_at": util.iso(), "changed": None,
            "ok": False, "stale": bool(cache), "error": message,
            "generation": old.get("generation", 0) + 1,
            "consecutive_failures": old.get("consecutive_failures", 0) + 1,
            "next_refresh_at": self._next_refresh(now, interval, bool(code)),
            "needs_review": bool(code), "review": review or (parsed or {}).get("review", {}),
        }
        if cache:
            info.update(usage=cache.get("usage", {}), reset_date=cache.get("reset_date"), nodes=len(cache["nodes"]),
                        regions=self._count_regions(cache["nodes"]))
        info.pop("candidate", None)
        info.pop("notify_at", None)
        if parsed:
            info["candidate"] = dict(raw_count=parsed["raw_count"], skipped=len(parsed["skipped"]),
                                     nodes=len(parsed["nodes"]), skip_reasons=self._skip_reasons(parsed))
        incident = old.get("incident", {})
        code = code or "refresh"
        if incident.get("resolved_at") or incident.get("code") != code:
            incident = {}
        info["incident"] = dict(code=code, first_at=incident.get("first_at", now), last_at=now,
                                count=incident.get("count", 0) + 1, stale=bool(cache),
                                review=info["review"], candidate=info.get("candidate"))
        if info["needs_review"] or info["consecutive_failures"] >= 2:
            info["notify_at"] = int(util.now().timestamp())
        if old.get("ok", True):
            # Reuse the per-source topic, but never let a previous incident silence a new one.
            info["notify_since"] = int(util.parse_iso(now).timestamp())

    def _inventory_failure(self, now, message):
        self.store.update(lambda latest: latest.update(source_error=True, last_error=message,
                                                       last_refresh_attempt_at=now))
        return {"ok": False, "error": message, "state": self.store.state}

    def _refresh_locked(self, force: bool, reason: str, only: str | None = None) -> dict[str, Any]:
        state = self.store.state
        now = state["last_refresh_attempt_at"] = util.iso()
        templates = self._template_versions()
        state.update(templates)
        try:
            srcs = load_sources(self.config, required=state.get("profile", {}).get("sources", {}))
        except SourceInventoryError as exc:
            return self._inventory_failure(now, str(exc))
        if only and not any(s["id"] == only for s in srcs):
            raise ValueError("unknown source")
        caches = {src["id"]: self.store.load_source_cache(src["id"]) for src in srcs}
        selected = [
            s
            for s in srcs
            if (only is None or s["id"] == only)
            and (
                not caches[s["id"]]
                or (s.get("kind") != "manual" and (force or only or self._sources_due(state, [s])))
            )
        ]
        for src in selected:
            self._progress(src["id"], "queued")
        updated = {}
        previous = dict(state["sources"])
        original = dict(caches)
        # Resolve against the previous publication, even when A and B fetch through one another.
        routes = fetch_routes.catalog(self.config, srcs, original.get, for_sources=selected)
        pins = {s["fetch_node"] for s in srcs if fetch_routes.pinned(s)}
        attempts = {s["id"]: [] for s in selected}
        with ThreadPoolExecutor(max_workers=min(6, max(1, len(selected)))) as pool:
            futures = {
                s["id"]: pool.submit(self._fetch, s, state.get("selections", {}).get(s["id"]),
                                     original[s["id"]], fetch_routes.resolve(s, routes), attempts[s["id"]], pins)
                for s in selected
            }
            for src in selected:
                sid = src["id"]
                try:
                    parsed = futures[sid].result()
                    cache = original[sid]
                    if cache:
                        skipped = len(parsed["skipped"])
                        before, after = len(cache["nodes"]), len(parsed["nodes"])
                        first_legacy = not src.get("managed") and not cache.get("validated")
                        more_skips = skipped > len(cache.get("skipped", []))
                        if ((skipped and first_legacy and sid not in state.get("selections", {}))
                                or (after < before and (more_skips or after * 2 < before))):
                            self._failure(state, src, previous.get(sid, {}), cache, now,
                                          f"候选节点 {before} → {after}，请调整节点确认", attempts[sid], parsed, "shrink")
                            continue
                    updated[sid] = caches[sid] = self._cache(state, src, parsed, now, cache)
                except subscriptions.SelectionIssue as exc:
                    self._failure(state, src, previous.get(sid, {}), original[sid], now, str(exc),
                                  attempts[sid], exc.parsed, exc.code, exc.review)
                except Exception as exc:
                    message = str(exc) if isinstance(exc, FormatError) else "订阅解析失败"
                    self._failure(state, src, previous.get(sid, {}), original[sid], now, message, attempts[sid])
        try:
            try:
                self._build(state, srcs, caches, updated, templates)
            except build.InvalidNode as exc:
                sid = exc.source_id
                if sid not in updated or not original[sid]:
                    raise
                # Only a core diagnostic tied to one updated source permits a single retry.
                src = next(s for s in selected if s["id"] == sid)
                del updated[sid]
                caches[sid] = original[sid]
                self._failure(state, src, previous.get(sid, {}), original[sid], now,
                              f"第 {exc.position + 1} 个已选节点的{exc.reason}，请调整选择", attempts[sid])
                self._build(state, srcs, caches, updated, templates)
        except SourceInventoryError as exc:
            return self._inventory_failure(now, str(exc))
        except Exception as exc:
            message = str(exc) if isinstance(exc, FormatError) else "生成失败，请检查模板和本地存储"

            def failed(latest):
                latest.update(templates, last_error=message, last_refresh_attempt_at=now, source_error=False)
                for src in selected:
                    sid = src["id"]
                    if sid not in updated:
                        latest["sources"][sid] = state["sources"][sid]
                    else:
                        self._failure(latest, src, previous.get(sid, {}), original[sid], now, message, attempts[sid])

            self.store.update(failed)
            result = {"ok": False, "error": message}
        else:
            result = {"ok": True, "profile_hash": state["profile_hash"], "meta": state["profile"]}
        final = self.store.state
        with self._thread_lock:
            if self._active:
                rows = self._jobs[self._active]["rows"]
                for sid in rows:
                    info = final["sources"][sid]
                    rows[sid] = {k: info.get(k) for k in (
                        "ok", "error", "stale", "nodes", "attempts", "changed",
                        "last_success_at", "last_attempt_at", "last_failure_at", "needs_review", "review", "candidate"
                    )}
                    rows[sid]["delta"] = info.get("nodes", 0) - previous.get(sid, {}).get("nodes", 0)
        for src in selected:
            self._finalize(final, src)
        return {**result, "state": final}

    def _history(self, state, sid):
        info = state["sources"][sid]
        self.store.add_usage_history(sid, info.get("usage", {}), info.get("nodes", 0), info["ok"], info["error"])

    def publish_imports(self, entries, revision, ticket, *, replace=False):
        if not self._lock.acquire(blocking=False):
            raise FormatError("正在更新聚合订阅，请稍后确认")
        self._running = True
        try:
            state = self.store.state
            if state.get("publication") == ticket:
                return
            original = load_sources(self.config, required=state.get("profile", {}).get("sources", {}))
            srcs = list(original)
            sid = entries[0][0]["id"] if len(entries) == 1 else None
            if not any(s["id"] == sid for s in srcs):
                sid = None
            if subscriptions.revision(srcs, state, sid) != revision:
                raise FormatError("来源或聚合版本已变化，请重新预览")
            existing = {s["id"] for s in srcs}
            new = [src for src, _, _ in entries if src["id"] not in existing]
            if new:
                srcs.extend(new)
                inline = {s["id"] for s in self.config.get("sources", [])}
                srcs.sort(key=lambda s: (s["id"] not in inline, s["id"] if s["id"] not in inline else ""))
            caches = {s["id"]: self.store.load_source_cache(s["id"]) for s in srcs}
            routes = fetch_routes.catalog(self.config, original, caches.get, for_sources=(s for s, _, _ in entries))
            for src, _, _ in entries:
                fetch_routes.require(src, routes)
            templates = self._template_versions()
            now = util.iso()
            state.update(templates, last_refresh_attempt_at=now, publication=ticket)
            updated = {}
            for src, parsed, policy in entries:
                sid = src["id"]
                state.setdefault("selections", {})[sid] = policy
                updated[sid] = caches[sid] = self._cache(state, src, parsed, now, caches[sid], manual=True)
            writes = [src for src, _, _ in entries] if replace else new
            self._build(state, srcs, caches, updated, templates, writes, replace, original)
            for src, _, _ in entries:
                self._finalize(state, src)
        finally:
            self._running = False
            self._lock.release()

    def _build(self, state, srcs, caches, updated, templates, new_sources=(), replace=False, original=None, removal=None):
        cfg = self.config
        if any(not c for c in caches.values()):
            raise FormatError("其他订阅缺少缓存，请先刷新")
        # Rebuild cached manual, offline and not-yet-due sources without recording
        # a successful fetch or changing selection fingerprints and timestamps.
        writes = dict(updated)
        nodes = []
        for src in srcs:
            sid = src["id"]
            cache = caches[sid]
            batch = [sources.node_from_dict(row) for row in cache["nodes"]]
            if any(node.source_id != sid for node in batch):
                raise FormatError("来源缓存归属不匹配，请重新核对节点")
            if sid not in updated and sources.relabel_cached(batch, src.get("region_overrides")):
                rows = [sources.node_to_dict(n) for n in batch]
                writes[sid] = {**cache, "nodes": rows}
            nodes.extend(batch)
        if not nodes:
            raise FormatError("没有可用节点")
        if len({n.name for n in nodes}) != len(nodes):
            raise FormatError("聚合内节点重名，请调整来源名称")
        # Establish the same source instance for IP and Google evidence before looking it up.
        previous = state.get("ip_instances", {})
        published = state.get("profile", {}).get("sources", {})
        replaced = {s["id"] for s in new_sources} if replace else set()
        state["ip_instances"] = {
            s["id"]: previous.get(s["id"], "") if s["id"] in published and s["id"] not in replaced
            else secrets.token_hex(12) for s in srcs
        }
        google_auto_state = state.get("google_auto") or {}
        eligible, pending = google_auto.for_publication(cfg, state, nodes)
        profile, meta = build.build_profile(
            nodes,
            build.load_rules(Path(cfg["paths"]["rules"]), cfg.get("local", {}).get("proxy_domains", ())),
            build.load_base(Path(cfg["paths"]["base"])),
            cfg.get("ai", {}).get("preferred"),
            float(cfg.get("ai", {}).get("max_auto_multiplier", 1)),
            rule_provider_base=f"http://127.0.0.1:{cfg['server']['port']}/rulesets/{cfg['server']['sub_token']}",
            google_auto=eligible,
        )
        for name, provider in profile.get("rule-providers", {}).items():
            if str(provider.get("url", "")).startswith(f"http://127.0.0.1:{cfg['server']['port']}/rulesets/"):
                path = available_ruleset(cfg, name)
                if not path or not path.is_file():
                    raise FormatError("缺少本机规则集，请检查安装文件")
        verge.mark_profile(cfg, profile, state.get("profile_hash"))
        meta["groups"] = len(profile["proxy-groups"])
        text = build.validated_text(profile, current_profile_path(cfg), state.get("profile_hash"), cfg["clash"], nodes)
        profile_hash = util.sha256_text(text)
        state.update(
            generated_at=util.iso(),
            profile_hash=profile_hash,
            profile=meta,
            google_auto_applied=google_auto_state.get("checked_at"),
            google_auto_pending=pending,
            usage_index=published_index(nodes, profile["proxy-groups"], profile_hash),
            last_build_at=util.iso(),
            last_error="",
            source_error=False,
        )
        with self.store.lock:
            if self._template_versions() != templates:
                raise FormatError("构建过程中模板已更新，请重新生成")
            if load_sources(cfg, required=()) != (srcs if original is None else original):
                raise SourceInventoryError("生成期间来源配置已变化，已保留原聚合，请重新生成")
            completed = util.iso()
            by_id = {s["id"]: s for s in srcs}
            for sid, cache in updated.items():
                state["sources"][sid]["last_success_at"] = completed
                incident = state["sources"][sid].get("incident")
                if incident and not incident.get("resolved_at"):
                    incident["resolved_at"] = completed
                if 0 < cache["usage"].get("expire", 0) <= time.time():
                    raise FormatError("订阅已过期，请更新后重新预览")
                policy = state.get("selections", {}).get(sid)
                if policy:
                    policy.setdefault("key_id", subscriptions.key_id(cfg))
                    if by_id[sid].get("kind") != "manual":
                        policy.setdefault("feed", rotation.binding(cfg, by_id[sid]))
            latest = self.store.state
            keys = (
                "sources",
                "source_error",
                "profile",
                "profile_hash",
                "google_auto_applied",
                "google_auto_pending",
                "ip_instances",
                "generated_at",
                "usage_index",
                "last_build_at",
                "last_error",
                "last_refresh_attempt_at",
                "publication",
                "selections",
                *templates,
            )
            latest.update({k: state[k] for k in keys if k in state})
            for sid in writes.keys() - updated.keys():
                info = latest["sources"].setdefault(sid, {})
                info["regions"] = self._count_regions(writes[sid]["nodes"])
            if removal:
                if any(self.store.load_source_cache(key) != value for key, value in caches.items()):
                    raise FormatError("删除影响已变化，请重新确认")
                latest.get("alerts", {}).pop(removal.sid, None)
                latest["removed"] = state["removed"]
                publication.publish(self.store, latest, writes, text, new_sources, replace, removal)
            else:
                publication.publish(self.store, latest, writes, text, new_sources, replace)

    def _count_regions(self, nodes: list[dict[str, Any]]) -> dict[str, int]:
        out: dict[str, int] = {}
        for node in nodes:
            group = node.get("region_group", "其他")
            out[group] = out.get(group, 0) + 1
        return out

    def _template_versions(self) -> dict[str, int | None]:
        versions = {"region_version": REGION_VERSION}
        for name in ("base", "rules"):
            try:
                versions[name + "_mtime"] = Path(self.config["paths"][name]).stat().st_mtime_ns
            except OSError:
                versions[name + "_mtime"] = None
        return versions

    def _sources_due(self, state: dict, source_cfg: list[dict]) -> bool:
        for src in source_cfg:
            if src.get("kind") == "manual":
                continue
            sid = src["id"]
            info = state.get("sources", {}).get(sid) or {}
            last = util.parse_iso(info.get("last_attempt_at"))
            if last is None:
                return True
            hours = float(src.get("refresh_hours", self.config.get("refresh_hours", 6)))
            if not info.get("ok") and not info.get("needs_review"):
                hours = 1
            if util.now() - last >= dt.timedelta(hours=hours):
                return True
        return False

    def due(self) -> bool:
        state = self.store.state
        try:
            srcs = load_sources(self.config, required=state.get("profile", {}).get("sources", {}))
        except SourceInventoryError:
            return not state.get("source_error")
        published = set(state.get("profile", {}).get("sources", {}))
        if state.get("source_error") or (published and published - {s["id"] for s in srcs} and not state.get("last_error")):
            return True
        if not current_profile_path(self.config).exists():
            return bool(srcs) and (not state.get("last_error") or self.retry_due())
        if any(state.get(k) != v for k, v in self._template_versions().items()):
            return True
        google_auto = state.get("google_auto") or {}
        if google_auto.get("checked_at") != state.get("google_auto_applied"):
            return True
        return self._sources_due(state, srcs)

    def retry_due(self) -> bool:
        state = self.store.state
        if not state.get("last_error"):
            return False
        last = util.parse_iso(state.get("last_refresh_attempt_at")) or util.parse_iso(state.get("last_build_at"))
        if last is None:
            return True
        return util.now() - last >= dt.timedelta(hours=1)
