"""A single local writer and undo log for the files comprising a publication."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import util
from .config import SourceInventoryError, current_profile_path, load_config, state_dir, state_path


def source_path(cfg, sid):
    return Path(cfg["paths"].get("sources_dir") or state_dir(cfg) / "sources.d") / (sid + ".yaml")


def recover(cfg):
    journal = state_dir(cfg) / ".publishing"
    if not journal.exists():
        return
    record = json.loads(journal.read_text(encoding="utf-8"))
    for filename, text in record["files"].items():
        path = Path(filename)
        if text is None:
            path.unlink(missing_ok=True)
        else:
            util.atomic_write_text(path, text, mode=0o600)
    created = record.get("created", {})
    if record.get("source"):  # Single-source journal from earlier versions.
        created[record["source"]] = record["source_hash"]
    for filename, digest in created.items():
        path = Path(filename)
        if not path.is_symlink() and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            path.unlink()
    if record.get("inline"):
        # The service loads config before taking the writer lock.
        cfg["sources"] = load_config(cfg["_config_path"])["sources"]
    journal.unlink()


@dataclass
class SourceEdit:
    path: Path
    before: str
    after: str | None
    inline: list | None
    sid: str

    def check(self):
        if (self.path.is_symlink() or not self.path.is_file() or self.path.stat().st_nlink != 1
                or self.path.read_text(encoding="utf-8") != self.before):
            raise SourceInventoryError("来源文件已变化，请重新加载")

    def write(self):
        self.check()
        if self.after is None:
            self.path.unlink()
        else:
            util.atomic_write_text(self.path, self.after, mode=0o600)

    def accept(self, cfg):
        if self.inline is not None:
            cfg["sources"] = self.inline


def _updated_source(source, changes):
    row = dict(source, **changes)
    if "fetch_order" in changes and "node" not in changes["fetch_order"]:
        row.pop("fetch_node", None)
    return row


def plan_source_edit(cfg, src, changes=None):
    """Locate the real owner, never derive a file to unlink from a request parameter."""
    sid = src["id"]
    main = Path(cfg["_config_path"])
    if load_config(main)["sources"] != cfg["sources"]:
        raise SourceInventoryError("主配置已在外部修改，请重新加载服务")
    inline = next((i for i, row in enumerate(cfg["sources"]) if row["id"].strip() == sid), None)
    if inline is not None:
        path = main
    else:
        directory = Path(cfg["paths"]["sources_dir"])
        if directory.is_symlink():
            raise SourceInventoryError("请检查来源目录")
        candidates = [p for p in directory.iterdir() if p.suffix in (".yml", ".yaml")
                      and not p.is_symlink() and p.is_file() and yaml.safe_load(p.read_text(encoding="utf-8"))["id"].strip() == sid]
        if len(candidates) != 1:
            raise SourceInventoryError("无法唯一定位来源文件")
        path = candidates[0]
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise SourceInventoryError("不支持修改链接文件")
    before = path.read_text(encoding="utf-8")
    raw = yaml.safe_load(before)
    rows = None
    if inline is not None:
        rows = list(cfg["sources"])
        if raw["sources"][inline]["id"].strip() != sid or load_config(main)["sources"] != rows:
            raise SourceInventoryError("来源已变化，请重新加载")
        if changes is None:
            rows.pop(inline)
            raw["sources"].pop(inline)
        else:
            rows[inline] = _updated_source(rows[inline], changes)
            raw["sources"][inline] = _updated_source(raw["sources"][inline], changes)
    else:
        check = dict(raw, id=raw["id"].strip(), label=raw["label"].strip(), url=raw.get("url", "").strip())
        check.setdefault("fetch_order", ["direct", "proxy"])
        check.setdefault("refresh_hours", cfg.get("refresh_hours", 6))
        if check != src:
            raise SourceInventoryError("来源已变化，请重新加载")
        raw = _updated_source(raw, changes) if changes is not None else None
    doc = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False) if raw is not None else None
    if doc is not None and yaml.safe_load(doc) != raw:
        raise SourceInventoryError("来源文件无法无损保存")
    return SourceEdit(path, before, doc, rows, sid)


@contextmanager
def writer(cfg):
    with (state_dir(cfg) / ".writer").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        recover(cfg)
        yield


def publish(store, state, updated, text, new_sources, replace=False, removal=None):
    """Caller holds store.lock. Only publish fully validated snapshots."""
    cfg = store.config
    journal = state_dir(cfg) / ".publishing"
    if journal.exists():
        raise RuntimeError("unfinished publication")
    profile = current_profile_path(cfg)
    paths = [state_path(cfg), profile] + [store.source_cache_path(sid) for sid in updated]
    if removal:
        removal.check()
        removed_cache = store.source_cache_path(removal.sid)
        if removed_cache.is_symlink() or (removed_cache.exists() and not removed_cache.is_file()):
            raise SourceInventoryError("请检查来源缓存文件")
        paths.extend([removal.path, removed_cache])
    docs = {
        source_path(cfg, src["id"]): yaml.safe_dump(src, allow_unicode=True, sort_keys=False)
        for src in new_sources
    }
    for target in docs:
        if replace:
            if not target.is_file() or target.is_symlink():
                raise FileNotFoundError
            paths.append(target)
        elif target.exists() or target.is_symlink():
            raise FileExistsError
    before = {str(p.absolute()): p.read_text(encoding="utf-8") if p.exists() else None for p in paths}
    util.atomic_write_json(
        journal,
        {
            "created": {} if replace else {str(p.absolute()): util.sha256_text(doc) for p, doc in docs.items()},
            "files": before,
            "inline": bool(removal and removal.inline is not None),
        },
        mode=0o600,
    )
    try:
        for sid, cache in updated.items():
            store.save_source_cache(sid, cache)
        for target, doc in docs.items():
            if replace:
                util.atomic_write_text(target, doc, mode=0o600)
                continue
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent) as temp:
                temp.write(doc)
                temp.flush()
                os.fsync(temp.fileno())
                os.link(temp.name, target)
        if removal:
            removal.write()
            removed_cache.unlink(missing_ok=True)
        util.atomic_write_text(profile, text, mode=0o600)
        util.atomic_write_json(store.path, state, mode=0o600)
        journal.unlink()
    except BaseException:
        recover(cfg)
        raise
    if removal:
        removal.accept(cfg)
    store._state = state
