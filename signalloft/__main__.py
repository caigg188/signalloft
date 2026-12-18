from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import yaml

from . import __version__, monitor, publication, verge
from .config import initialize, load_config
from .refresh import RefreshManager
from .scheduler import Scheduler
from .service_log import ServiceLog
from .server import SignalLoftApp, make_server
from .state import StateStore


def setup_logging(config: dict, *, service=False) -> ServiceLog:
    logs = ServiceLog(config)
    handlers = [logs]
    if not service or sys.stderr.isatty():
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=logging.INFO, handlers=handlers)
    return logs


def cmd_serve(config: dict, open_panel=False) -> int:
    logs = setup_logging(config, service=True)
    log = logging.getLogger("signalloft")
    store = StateStore(config)
    refresher = RefreshManager(config, store)
    if not Path(config["clash"]["binary"]).is_file():
        verge.discover(config)
    server = make_server(config, store, refresher, logs=logs)
    scheduler = Scheduler(config, store, refresher, reminders=server.app.reminders, logs=logs,
                          ip_history=server.app.ip_quality.history, exits=server.app.exits,
                          site_diagnostics=server.app.site_diagnostics,
                          site_runner=server.app.auto_site_probe)
    server.app.usage.start()
    scheduler.start()

    def shutdown(_signum, _frame):
        log.info("shutting down")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    log.info("listening on local port %s", config["server"]["port"])
    try:
        if open_panel and sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", f"http://127.0.0.1:{config['server']['port']}/"])
        server.serve_forever(poll_interval=0.5)
    finally:
        scheduler.stop()
        server.app.usage.stop()
        server.server_close()
    return 0


def cmd_refresh(config: dict) -> int:
    setup_logging(config)
    store = StateStore(config)
    refresher = RefreshManager(config, store)
    result = refresher.refresh(force=True, reason="cli")
    print(json.dumps({"ok": result.get("ok"), "error": result.get("error", ""), "profile_hash": result.get("profile_hash"), "meta": result.get("meta", {})}, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def cmd_check(config: dict, dry_run: bool) -> int:
    setup_logging(config)
    store = StateStore(config)
    result = monitor.run_check(config, store, dry_run=dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def cmd_status(config: dict) -> int:
    store = StateStore(config)
    refresher = RefreshManager(config, store)
    app = SignalLoftApp(config, store, refresher)
    print(json.dumps(app.status(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="signalloft")
    parser.add_argument("--config", default=os.environ.get("SIGNALLOFT_CONFIG"))
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve").add_argument("--open", action="store_true", help="启动后打开面板")
    sub.add_parser("refresh")
    check = sub.add_parser("check")
    check.add_argument("--dry-run", action="store_true")
    sub.add_parser("status")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.command in (None, "serve"):
            initialize(args.config)
        config = load_config(args.config)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(f"请检查 config.yaml 和可选的 .local/settings.yaml ({type(exc).__name__})")
    if args.command == "status":
        return cmd_status(config)
    try:
        with publication.writer(config):
            if args.command in (None, "serve"):
                return cmd_serve(config, getattr(args, "open", False))
            if args.command == "refresh":
                return cmd_refresh(config)
            if args.command == "check":
                return cmd_check(config, args.dry_run)
    except BlockingIOError:
        parser.error("服务已运行，请在本机面板中操作")
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
