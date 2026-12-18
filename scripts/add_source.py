#!/usr/bin/env python3
"""Add a new long-lived subscription to signalloft's sources.d directory."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

PROJECT = Path(__file__).resolve().parent.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from signalloft import importer, publication, subscriptions  # noqa: E402
from signalloft.config import load_config, load_sources, load_yaml  # noqa: E402
from signalloft.refresh import RefreshManager  # noqa: E402
from signalloft.state import StateStore  # noqa: E402

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")


def clash_verge_url(cfg: dict, name: str | None, uid: str | None) -> str:
    field, value = ("uid", uid) if uid is not None else ("name", name)
    if not value:
        raise SystemExit("请填写 Clash Verge 远程订阅名称或 UID")
    data_dir = cfg["clash"]["data_dir"]
    if not isinstance(data_dir, str) or not data_dir.strip():
        raise SystemExit("请检查 clash.data_dir，不能使用空目录名")
    try:
        data = load_yaml(Path(data_dir) / "profiles.yaml")
    except (OSError, ValueError, yaml.YAMLError):
        raise SystemExit("无法读取 Clash Verge 订阅列表，请检查 clash.data_dir 和 profiles.yaml") from None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise SystemExit("Clash Verge 的 profiles.yaml 格式无效")
    # Check ambiguity before validating links, even if only one entry has a usable URL.
    matches = [item for item in data["items"] if isinstance(item, dict)
               and item.get("type") == "remote" and item.get(field) == value]
    if not matches:
        raise SystemExit("Clash Verge 里找不到指定的远程订阅")
    if len(matches) > 1:
        if uid is None:
            raise SystemExit("Clash Verge 存在同名远程订阅，请用 --from-clash-verge-uid 指定 UID")
        raise SystemExit("Clash Verge 远程订阅 UID 重复，请检查 profiles.yaml")
    url = matches[0].get("url")
    if not isinstance(url, str):
        raise SystemExit("Clash Verge 远程订阅缺少链接")
    try:
        subscriptions.remote_url(url)
    except importer.ImportIssue as exc:
        raise SystemExit(str(exc)) from None
    return url


def parse_order(value: str) -> list[str]:
    order = [x.strip() for x in value.split(",") if x.strip()]
    if not order or len(order) != len(set(order)) or any(x not in ("proxy", "direct") for x in order):
        raise SystemExit("--fetch-order 支持 direct、proxy 或两者的有序组合")
    return order


def api(cfg: dict, method: str, path: str, body: dict | None = None, timeout: float = 10) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{cfg['server']['port']}{path}",
        data=data,
        method=method,
        headers={
            "Origin": f"http://127.0.0.1:{cfg['server']['port']}",
            "X-SignalLoft-Token": cfg["server"]["ui_token"],
            "Content-Type": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise SystemExit(json.loads(exc.read()).get("error", "导入请求失败")) from None


def main() -> int:
    parser = argparse.ArgumentParser(description="向本机聚合添加一个新订阅")
    parser.add_argument("--id", required=True, help="短 id，例如 newair；节点名前缀用 --label")
    parser.add_argument("--label", required=True, help="显示名/节点前缀，例如 新机场")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="公网 HTTPS 订阅 URL")
    source.add_argument("--from-clash-verge", dest="from_clash", help="按名称选择 Clash Verge 远程订阅")
    source.add_argument("--from-clash-verge-uid", dest="from_uid", help="按 UID 选择 Clash Verge 远程订阅")
    parser.add_argument("--fetch-order", default="direct,proxy", help="direct,proxy（直连不通再走本机代理）")
    parser.add_argument("--refresh-hours", type=float, default=6)
    parser.add_argument("--force", action="store_true", help="覆盖 sources.d 里同 id 的文件")
    parser.add_argument("--dry-run", action="store_true", help="只拉取和校验，不写入、不触发刷新")
    parser.add_argument("--config", default=os.environ.get("SIGNALLOFT_CONFIG"))
    args = parser.parse_args()

    if not ID_RE.match(args.id):
        raise SystemExit("--id 需为 2-32 位小写字母/数字/下划线/短横线")
    label = args.label.strip()
    if not label or len(label) > 24 or any(ch in label for ch in "|,，\n\r"):
        raise SystemExit("--label 需为 1-24 个字符，且不含 | 或逗号")

    try:
        cfg = load_config(args.config)
    except (OSError, ValueError, yaml.YAMLError):
        raise SystemExit("无法读取 SignalLoft 配置，请检查 --config") from None
    url = args.url or clash_verge_url(cfg, args.from_clash, args.from_uid)
    sources_dir = Path(cfg["paths"]["sources_dir"]).expanduser()
    source_path = sources_dir / f"{args.id}.yaml"
    config_ids = {s["id"] for s in cfg.get("sources", []) or []}
    if args.id in config_ids:
        raise SystemExit(f"id {args.id} 已存在于 config.yaml，不能通过 sources.d 覆盖；请直接编辑 config.yaml")
    if source_path.exists() and not args.force:
        raise SystemExit(f"sources.d 已存在 {source_path.name}，需要 --force 才覆盖")
    existing = {s["id"] for s in load_sources(cfg)}
    if args.id in existing and not source_path.exists():
        raise SystemExit(f"id {args.id} 已在其他来源文件里存在")

    request = {
        "id": args.id,
        "label": label,
        "value": url,
        "hours": args.refresh_hours,
        "mode": ",".join(parse_order(args.fetch_order)),
        "replace": bool(source_path.exists() and args.force),
    }

    def submit(local=None):
        def call(action, body):
            if local is None:
                return api(cfg, "POST", "/api/imports/" + action, body, timeout=120)
            if action == "preview":
                return local.preview(body)
            if action == "commit":
                return local.commit(**body)

        view = call("preview", request)
        print(f"{label} · {view['format']} · 可导入 {len(view['nodes'])} 个，跳过 {len(view['skipped'])} 个")
        if args.dry_run:
            call("discard", {"ticket": view["ticket"]})
            print("仅预览，未发布")
            return
        call("commit", {"ticket": view["ticket"], "selected": [n["ref"] for n in view["nodes"]], "future": True})
        print("已保存来源并生成聚合订阅")

    try:
        try:
            with publication.writer(cfg):
                submit(importer.Imports(RefreshManager(cfg, StateStore(cfg))))
        except BlockingIOError:
            submit()
    except importer.ImportIssue as exc:
        raise SystemExit(str(exc)) from None
    except (ValueError, OSError, yaml.YAMLError):
        raise SystemExit("导入未确认，请检查面板与本地配置") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
