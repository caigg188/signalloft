from __future__ import annotations

import logging
import sqlite3
import threading
import time

from . import google_auto
from .config import current_profile_path, load_sources
from .monitor import check_due, run_check
from .refresh import RefreshManager
from .reminders import Reminders
from .rulesets import RuleSetManager
from .state import StateStore

log = logging.getLogger("signalloft.scheduler")


class Scheduler:
    def __init__(self, config: dict, store: StateStore, refresher: RefreshManager,
                 ruleset_manager: RuleSetManager | None = None, *, reminders: Reminders | None = None, logs=None,
                 ip_history=None, exits=None, site_diagnostics=None, site_runner=None):
        self.config = config
        self.store = store
        self.refresher = refresher
        self.reminders = reminders
        self.logs = logs
        self.ip_history = ip_history
        self.exits = exits
        self.site_diagnostics = site_diagnostics
        self.site_runner = site_runner
        self._google_auto_lock = threading.Lock()
        self._next_prune = 0
        self.ruleset_manager = ruleset_manager or RuleSetManager(config, store)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self.exits:
            self.exits.stop.set()
            if self.exits.worker:
                self.exits.worker.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("scheduler tick failed")
            self._stop.wait(30)

    def tick(self) -> None:
        if self.logs:
            self.logs.maintain()
        if self.ip_history and time.monotonic() >= self._next_prune:
            self._next_prune = time.monotonic() + 300
            try:
                self.ip_history.prune()
            except (sqlite3.Error, OSError):
                log.warning("IP report storage unavailable")
        if self.exits:
            try:
                self.exits.tick()
            except (sqlite3.Error, OSError):
                log.warning("Exit update storage unavailable")
        if self.site_diagnostics and self.site_runner:
            try:
                self.site_diagnostics.tick(self.site_runner)
            except (sqlite3.Error, OSError):
                log.warning("Site diagnostics storage unavailable")
        if not load_sources(self.config) and not self.store.state.get("profile", {}).get("sources"):
            return
        if self.ruleset_manager.due() and not self.ruleset_manager.running:
            self.ruleset_manager.start()
        if not self.refresher.running and (self.refresher.due() or self.refresher.retry_due()):
            self.refresher.start(force=False, reason="scheduled")
        if self.reminders and not self.refresher.running:
            self.reminders.start(self.refresher)
        if not self.refresher.running:
            self.refresher.retry_notifications()
        if not current_profile_path(self.config).exists() or self.refresher.running:
            return
        self._tick_google_auto()
        if not self.config.get("monitor", {}).get("enabled", True):
            return
        if not check_due(self.config, self.store) or not self.store.check_lock.acquire(blocking=False):
            return
        threading.Thread(target=self._run_check, daemon=True).start()

    def _run_check(self) -> None:
        try:
            run_check(self.config, self.store)
        except Exception:
            log.exception("scheduled google check failed")
        finally:
            self.store.check_lock.release()

    def _tick_google_auto(self) -> None:
        if not google_auto.due(self.config, self.store):
            return
        if not self._google_auto_lock.acquire(blocking=False):
            return
        threading.Thread(target=self._run_google_auto, daemon=True).start()

    def _run_google_auto(self) -> None:
        try:
            google_auto.scan(self.config, self.store)
        except Exception:
            log.exception("google auto scan failed")
        finally:
            self._google_auto_lock.release()
