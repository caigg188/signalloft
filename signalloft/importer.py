"""A bounded, private preview followed by an explicit, idempotent publication."""

from __future__ import annotations

import math
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import build, fetch_routes, network, publication, sources, subscriptions
from .config import load_sources, load_yaml
from .formats import MAX_ROWS, FormatError as ImportIssue
from .regions import region_info


class InvalidSelection(ImportIssue):
    def __init__(self, ref, reason):
        super().__init__(f"标记节点的{reason}，请调整选择。原配置未变")
        self.ref = ref


def profiles(cfg, *, updates=None):
    path = Path(cfg["clash"]["data_dir"]) / "profiles.yaml"
    if not path.is_file():
        return {}
    result = {}
    for item in (load_yaml(path) or {}).get("items") or []:
        if not isinstance(item, dict) or item.get("type") != "remote":
            continue
        uid, name, url = item.get("uid"), item.get("name"), item.get("url")
        if not all(isinstance(x, str) and x for x in (uid, name, url)) or "://" in name:
            continue
        try:
            subscriptions.remote_url(url)
        except ImportIssue:
            continue
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", uid):
            continue
        result[uid] = (name, url)
        stamp = item.get("updated")
        if updates is not None and type(stamp) is int and 0 < stamp < 10**10:
            updates[uid] = stamp
    return result


def validate_source(sid, label, existing):
    if not isinstance(sid, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,31}", sid):
        raise ImportIssue("来源 ID 需要 2–32 位小写字母、数字、横线或下划线")
    if (
        not isinstance(label, str)
        or not re.fullmatch(r"[^|,，\x00-\x1f]{1,24}", label)
        or label.strip() != label
        or "://" in label
        or "@" in label
    ):
        raise ImportIssue("来源名需要 1–24 个字符，请勿填写链接、竖线或逗号")
    if any(s["id"] == sid or s["label"] == label for s in existing):
        raise ImportIssue("来源 ID 或名称已存在")


class Imports:
    def __init__(self, refresher):
        self.refresher = refresher
        self.config = refresher.config
        self.sessions = {}
        self.receipts = {}
        self.lock = threading.Lock()
        self.timer = None

    def _expire(self):
        now = time.monotonic()
        for records in (self.sessions, self.receipts):
            for key in list(records):
                if records[key]["expires"] <= now:
                    del records[key]

    def _sweep(self):
        with self.lock:
            self._expire()
            self.timer = None
            if self.sessions:
                self._schedule()

    def _schedule(self):
        if self.timer is None:
            delay = max(1, min(x["expires"] for x in self.sessions.values()) - time.monotonic())
            self.timer = threading.Timer(delay, self._sweep)
            self.timer.daemon = True
            self.timer.start()

    def named(self, sid, label, profile):
        validate_source(sid, label, load_sources(self.config))
        found = [uid for uid, (name, _) in profiles(self.config).items() if profile == name]
        if len(found) != 1:
            raise ImportIssue("未找到唯一的远程配置")
        view = self.preview({"id": sid, "label": label, "uid": found[0], "mode": "direct,proxy"})
        return self.commit(view["ticket"], [n["ref"] for n in view["nodes"]], True)

    def _resolve(self, body, srcs, registry):
        cfg = self.config
        value = ""
        replace = False
        if set(body) == {"source"}:
            src = next((s for s in srcs if s["id"] == body["source"]), None)
            if not src:
                raise ImportIssue("来源不存在")
        else:
            if (
                body.keys() - {"id", "label", "mode", "value", "uid", "hours", "replace"}
                or ("uid" in body) == ("value" in body)
            ):
                raise ValueError
            settings = fetch_routes.settings(body.get("mode"), legacy=True)
            sid = body.get("id") or "src_" + secrets.token_hex(5)
            hours = body.get("hours", cfg.get("refresh_hours", 6))
            if type(hours) not in (float, int) or not math.isfinite(hours) or not 0.25 <= hours <= 8760:
                raise ImportIssue("请检查刷新间隔")
            if body.get("replace") is True:
                validate_source(sid, body.get("label"), [])
                path = publication.source_path(cfg, sid)
                if (
                    not path.is_file()
                    or path.is_symlink()
                    or not any(s["id"] == sid for s in srcs)
                    or load_yaml(path).get("id") != sid
                    or any(s["id"] == sid for s in cfg.get("sources", []))
                ):
                    raise ImportIssue("只可替换 sources.d 下同 ID 的独立配置")
                replace = True
                srcs = [s for s in srcs if s["id"] != sid]
            value = body.get("value", "")
            if not isinstance(value, str):
                raise ValueError
            value = value.strip()
            label = body.get("label", "")
            if "uid" in body:
                choice = registry.get(body["uid"])
                if not choice:
                    raise ImportIssue("找不到此远程配置，请重新选择")
                label = label or re.sub(r"[|,，@\x00-\x1f]+", " ", choice[0])[:24].strip()
                value = choice[1]
            remote = value.lower().startswith(("http://", "https://")) and "\n" not in value
            if replace and not remote:
                raise ImportIssue("只支持替换为远程订阅")
            if remote:
                parsed_url = subscriptions.remote_url(value)
                label = label or parsed_url.hostname[:24]
                if any(s["url"] == value for s in srcs):
                    raise ImportIssue("已导入此地址，请在已有来源中调整节点")
            if not label:
                label = "手动节点 " + str(len(srcs) + 1)
            if not body.get("label"):
                base, num = label, 2
                names = {s["label"] for s in srcs}
                while label in names:
                    label = f"{base[:18]} {num}"
                    num += 1
            validate_source(sid, label, srcs)
            src = {"id": sid, "label": label, "kind": "remote" if remote else "manual", "managed": True}
            if remote:
                src.update(url=value, refresh_hours=hours, **settings)
        return src, value, replace

    def _read(self, src, value, policy, route, pins=()):
        cfg = self.config
        manual = src.get("kind") == "manual"
        if manual:
            parsed = subscriptions.manual(src) if "items" in src else subscriptions.parse(src, value, {})
        else:
            result = subscriptions.fetch(src, cfg.get("fetch_proxy"), config=cfg, route=route)
            if not result.ok:
                raise ImportIssue(result.error)
            parsed = subscriptions.parse(src, result.body, result.headers)
            parsed["attempts"] = result.attempts
        nodes = parsed["nodes"]
        cache = self.refresher.store.load_source_cache(src["id"]) if not value else None
        managed = not value and not manual and bool(policy or src.get("managed"))
        match = subscriptions.compare(cfg, nodes, policy, cache, managed=managed, source=src,
                                      pins=pins, skipped=len(parsed["skipped"]))
        parsed["rotated_names"] = match["rotated_names"]
        parsed["review"] = {**match["review"], "auto": False}
        verified = match["verified"]
        chosen = match["chosen"]
        previous_count = match["previous"] if cache else None
        limit = float(cfg.get("ai", {}).get("max_auto_multiplier", 1))
        refs = [secrets.token_urlsafe(12) for _ in nodes]
        pinned = {i for i, n in enumerate(nodes) if pins and subscriptions.identity(cfg, n) in pins}
        part = dict(previous=policy if verified else None, src=src, parsed=parsed, refs=refs,
                    grant=match["grant"], suggested=match["suggested"], pinned=pinned)
        return part, {
            "review": parsed["review"],
            "label": src["label"],
            "format": parsed["format"],
            "interval": src.get("refresh_hours"),
            "mode": ("指定节点 · " + route.display["name"]) if route else " / ".join(src.get("fetch_order", [])),
            "manual": manual,
            "future": verified and not manual and (policy or {}).get("future", True),
            "reselect": not verified,
            "previous_count": previous_count,
            "usage": parsed["usage"],
            "missing": match["missing"],
            "matched": match["matched"],
            "skipped": parsed["skipped"],
            "nodes": [
                {
                    "ref": refs[i],
                    "name": n.original_name,
                    **region_info(n.region),
                    "protocol": n.protocol,
                    "area": n.region_group,
                    "multiplier": n.multiplier,
                    "multiplier_known": sources.advertised_multiplier(n.original_name) is not None,
                    "auto_eligible": n.multiplier <= limit,
                    "selected": i in chosen,
                    "changes": match["changes"].get(i, []),
                    "pinned": i in pinned,
                    "match": match["kinds"][i],
                }
                for i, n in enumerate(nodes)
            ],
        }

    def preview(self, body):
        self._expire()
        if "source" not in body:
            body = {"mode": "direct,proxy", **body}
        state = self.refresher.store.state
        srcs = load_sources(self.config, required=state.get("profile", {}).get("sources", {}))
        sid = body.get("id") if body.get("replace") else body.get("source")
        revision = subscriptions.revision(srcs, state, sid if isinstance(sid, str) else None)
        registry = profiles(self.config) if "uid" in body or "uids" in body else {}
        if "uids" in body:
            uids = body["uids"]
            labels = body.get("labels", {})
            modes = body.get("modes", {})
            if (
                body.keys() - {"uids", "mode", "labels", "modes"}
                or "mode" not in body
                or not isinstance(uids, list)
                or not uids
                or not all(isinstance(uid, str) and uid in registry for uid in uids)
                or len(set(uids)) != len(uids)
                or not isinstance(modes, dict)
                or modes.keys() - set(uids)
                or not isinstance(labels, dict)
                or labels.keys() - set(uids)
                or not all(isinstance(name, str) for name in labels.values())
            ):
                raise ImportIssue("请重新选择本机远程订阅")
            if len({registry[uid][1] for uid in uids}) != len(uids):
                raise ImportIssue("所选来源包含重复的订阅地址，同一地址请只选一个")
            requests = [{"uid": uid, "mode": modes.get(uid, body["mode"]), "label": labels.get(uid, "")} for uid in uids]
        else:
            requests = [body]
        # Resolve all names and URLs from a single registry snapshot before
        # fetching anything. Reserve generated labels within this batch.
        original = list(srcs)
        inputs = []
        for number, request in enumerate(requests, 1):
            try:
                src, value, replace = self._resolve(request, srcs, registry)
            except ImportIssue as exc:
                if len(requests) == 1:
                    raise
                raise ImportIssue(f"第 {number} 个来源无法导入，{exc}") from None
            policy = None if replace else state.get("selections", {}).get(src["id"])
            inputs.append((src, value, policy))
            if len(requests) > 1:
                srcs.append(src)

        with self.refresher.store.lock:
            routes = fetch_routes.catalog(self.config, original, self.refresher.store.load_source_cache,
                                          for_sources=(s for s, _, _ in inputs))
        for src, _, _ in inputs:
            fetch_routes.require(src, routes)
        pins = {s["fetch_node"] for s in original if fetch_routes.pinned(s)}
        inputs = [(s, value, policy, fetch_routes.resolve(s, routes), pins) for s, value, policy in inputs]
        if len(inputs) == 1:
            part, view = self._read(*inputs[0])
            parts = [part]
            if view["missing"] or view["review"]["pinned"]:
                doc, digest = network._read_profile(self.config)
                if digest and digest == state.get("profile_hash"):
                    owned = {name for name, owner in state.get("usage_index", {}).get("owners", {}).items()
                             if owner == sid}
                    view["groups"] = [g["name"] for g in doc.get("proxy-groups", [])
                                      if owned.intersection(g.get("proxies", []))]
        else:
            parts, view = self._batch(inputs)
        ticket = secrets.token_urlsafe(24)
        while len(self.sessions) >= 3:
            self.sessions.pop(next(iter(self.sessions)))
        self.sessions[ticket] = dict(
            parts=parts, revision=revision, replace=replace, key_id=subscriptions.key_id(self.config),
            expires=time.monotonic() + 600,
        )
        self._schedule()
        return dict(view, ok=True, ticket=ticket)

    def _batch(self, inputs):
        parts, nodes, skipped, labels, formats = [], [], [], [], set()
        route_labels = set()
        workers = 4
        # Bound the number of in-flight downloads and enforce the existing
        # row limit across the whole ticket, including skipped rows.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for offset in range(0, len(inputs), workers):
                pending = [pool.submit(self._read, *args) for args in inputs[offset : offset + workers]]
                for index, job in enumerate(pending, offset):
                    try:
                        part, view = job.result()
                    except ImportIssue as exc:
                        raise ImportIssue(f"第 {index + 1} 个来源验证失败，{exc}") from None
                    parts.append(part)
                    labels.append(view["label"])
                    route_labels.add(view["mode"])
                    formats.add(view["format"])
                    nodes.extend(dict(n, source=index) for n in view["nodes"])
                    skipped.extend(dict(s, source=index) for s in view["skipped"])
                    if len(nodes) + len(skipped) > MAX_ROWS:
                        raise ImportIssue(f"单次最多处理 {MAX_ROWS} 条节点，请分批导入")
        common = parts[0]["src"]
        return parts, {
            "label": f"{len(parts)} 个来源", "labels": labels, "nodes": nodes, "skipped": skipped,
            "format": next(iter(formats)) if len(formats) == 1 else "多种格式",
            "manual": False, "future": True, "missing": 0,
            "mode": next(iter(route_labels)) if len(route_labels) == 1 and all(
                part["src"].get("fetch_node") == common.get("fetch_node")
                and part["src"]["fetch_order"] == common["fetch_order"] for part in parts
            ) else "按来源设置",
            "interval": common["refresh_hours"],
        }

    def commit(self, ticket, selected, future, remember=None, confirm_pins=False):
        self._expire()
        if (
            not isinstance(ticket, str)
            or type(future) is not bool
            or type(confirm_pins) is not bool
            or (remember is not None and type(remember) is not bool)
            or not isinstance(selected, list)
            or not selected
            or not all(isinstance(r, str) for r in selected)
            or len(set(selected)) != len(selected)
        ):
            raise ImportIssue("请至少选择一个节点并核对选择")
        if ticket in self.receipts:
            receipt = self.receipts[ticket]
            if (selected, future, remember, confirm_pins) != receipt["request"]:
                raise ImportIssue("该预览已提交，请重新预览")
            return receipt["result"]
        preview = self.sessions.get(ticket)
        if not preview:
            raise ImportIssue("预览已过期，请重新验证")
        if preview["key_id"] != subscriptions.key_id(self.config):
            raise ImportIssue("选择密钥已变化，请重新预览")
        wanted = set(selected)
        parts = preview["parts"]
        if wanted.difference(*(part["refs"] for part in parts)):
            raise ImportIssue("预览已变化，请重新验证")
        if remember is not None and (len(parts) != 1 or not parts[0]["grant"]):
            raise ImportIssue("当前预览不能授权自动沿用")
        entries = []
        selected_refs = {}
        for part in parts:
            indices = [i for i, ref in enumerate(part["refs"]) if ref in wanted]
            if indices:
                if not confirm_pins and (part["parsed"]["review"]["pinned"] or part["pinned"].difference(indices)):
                    raise ImportIssue("指定拉取节点将失效，请确认后再更新")
                selected_refs[part["src"]["id"]] = [part["refs"][i] for i in indices]
                entries.append(self._selection(part, set(indices), future, remember))
        try:
            self.refresher.publish_imports(entries, preview["revision"], ticket, replace=preview["replace"])
        except build.InvalidNode as exc:
            refs = selected_refs.get(exc.source_id, [])
            if exc.position < len(refs):
                raise InvalidSelection(refs[exc.position], exc.reason) from None
            raise
        sources = [src for src, _, _ in entries]
        result = {"ok": True, "count": len(selected)}
        if len(sources) == 1:
            result.update(source=sources[0]["id"], label=sources[0]["label"])
        else:
            result.update(sources=[s["id"] for s in sources], label=f"{len(sources)} 个来源")
        self.receipts[ticket] = dict(result=result, request=(selected, future, remember, confirm_pins),
                                     expires=preview["expires"])
        del self.sessions[ticket]
        return result

    def _selection(self, part, indices, future, remember):
        src, parsed = part["src"], part["parsed"]
        manual = src.get("kind") == "manual"
        policy = subscriptions.selection(self.config, parsed["nodes"], indices, future and not manual,
                                         source=src, previous=part["previous"])
        if remember:
            if not indices.intersection(part["suggested"]) or policy.get("feed") != part["grant"]["feed"]:
                raise ImportIssue("请核对本次变更后再授权")
            policy["template_grant"] = part["grant"]
        elif remember is False and policy.get("template_grant") == part["grant"]:
            policy.pop("template_grant")
        # The ticket refers to exact rows. Apply the policy only on subsequent refreshes.
        filtered = subscriptions.selected(self.config, parsed, indices, remote=not manual)
        if manual and "items" not in src:
            src = dict(
                src,
                items=[dict(n.proxy, name=n.original_name) for n in filtered["nodes"]],
                format=parsed["format"],
            )
            filtered = subscriptions.manual(src)
        return src, filtered, policy
