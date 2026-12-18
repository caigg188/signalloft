import datetime as dt
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from unittest.mock import Mock, patch

from signalloft import ip_history, ip_quality, network, usage_store, util
from signalloft.scheduler import Scheduler


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = {"paths": {"state_dir": tmp.name}}
        self.quality = ip_quality.ManualLookup(self.cfg)
        self.quality.key_store.initialize()
        self.history = self.quality.history
        self.now = int(time.time())
        self.doc = {"proxies": [{"name": name, "server": "private.invalid", "type": "ss",
                                 "password": "do-not-store"} for name in ("A", "B")]}
        self.mock("signalloft.network._profile", return_value=self.doc)
        self.mock("signalloft.ip_history.time.time", side_effect=lambda: self.now)
        self.mock("signalloft.util.now", side_effect=lambda: dt.datetime.fromtimestamp(self.now, util.TZ))
        self.lookup = self.mock("signalloft.ip_sources.lookup", side_effect=lambda k, *a, **kw:
                                {"state": "ok", "asns": [64496]} if k == "ripe" else {"state": "ok"})
        self.observe = self.mock("signalloft.ip_probe.observe")

    def mock(self, target, **kw):
        mock = patch(target, **kw)
        self.addCleanup(mock.stop)
        return mock.start()

    def measure(self, index, ip="1.1.1.1", state="normal"):
        ref = list(network.published_nodes(self.doc))[index][0] if index is not None else None
        self.observe.return_value = {
            "node_ref": ref, "echoes": [{"ip": ip}], "binding": "stable", "observed_at": util.iso(),
            "checks": [{"id": "claude", "state": state}] if ref else [],
        }
        request = {"kind": "node", "ref": ref} if ref else {"kind": "web"}
        handle = self.quality.observe(request)["id"]
        return handle, self.quality.query(ip, observation=handle)

    def test_shared_ip_survives_restart_and_manual_overwrite_without_rebinding(self):
        a, first = self.measure(0)
        self.now += 100
        b, second = self.measure(1, state="region")
        self.now += 100
        self.quality.query(first["ip"])
        self.assertEqual(self.quality.recall([a, b]), {})
        self.lookup.reset_mock()
        self.observe.reset_mock()
        self.doc["proxies"].reverse()
        with patch.object(network, "_REF_KEY", b"new-process"):
            fresh = ip_history.History(self.cfg)
            row, = fresh.page()["entries"]
            self.assertEqual(row["kind"], "manual")
            self.assertNotIn("observation", row["report"])
            checks = {c["observation"]["node_ref"]: c for c in row["nodes"]}
            rb, ra = [ref for ref, _ in network.published_nodes(self.doc)]
            self.assertEqual(checks[ra]["observation"]["checks"][0]["state"], "normal")
            self.assertEqual(checks[rb]["observation"]["checks"][0]["state"], "region")
            self.assertEqual(checks[ra]["expires"], first["history"]["expires"])
            self.assertEqual(checks[rb]["expires"], second["history"]["expires"])
            self.doc["proxies"][1]["server"] = "changed.invalid"
            row, = fresh.page()["entries"]
            remaining, = row["nodes"]
            self.assertEqual(remaining["observation"]["checks"][0]["state"], "region")
            self.assertNotIn("invalid", json.dumps(row))
        self.lookup.assert_not_called()
        self.observe.assert_not_called()
        db = self.history.path.read_bytes()
        for token in ("private.invalid", "do-not-store", a, b, first["observation"]["node_ref"]):
            self.assertNotIn(token.encode(), db)
        self.assertEqual(self.history.path.stat().st_mode & 0o777, 0o600)

    def test_rolling_cutoff_on_reads_and_prune_idle_database(self):
        _, first = self.measure(0)
        self.now += 30
        _, second = self.measure(None)
        self.now = first["history"]["expires"] - 1
        self.assertEqual(len(self.history.page()["entries"][0]["nodes"]), 1)
        self.now += 1
        row, = self.history.page()["entries"]
        self.assertEqual((row["kind"], row["nodes"]), ("web", []))
        self.now = second["history"]["expires"]
        self.assertFalse(self.history.page()["entries"])
        rev = self.history.revision
        self.history.prune()
        self.assertNotEqual(self.history.revision, rev)
        with closing(sqlite3.connect(self.history.path)) as db:
            for table in ("ip_reports", "ip_node_checks"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_background_prune_and_usage_clear_are_independent(self):
        settings = usage_store.initialize(self.history.path)
        self.measure(0)
        usage_store.update_config(self.history.path, settings, "all")
        self.assertEqual(len(self.history.page()["entries"]), 1)
        self.now += ip_history.LIFETIME
        task = Scheduler(self.cfg, Mock(state={}), Mock(), Mock(), ip_history=self.history)
        with patch("signalloft.scheduler.load_sources", return_value=[]):
            task.tick()
        with closing(sqlite3.connect(self.history.path)) as db:
            self.assertFalse(db.execute("SELECT * FROM ip_reports").fetchall())
            self.assertEqual(db.execute("SELECT count(*) FROM usage_config").fetchone()[0], len(settings))

    def test_old_ip_does_not_replace_newer_node_assignment(self):
        handle, _ = self.measure(0)
        self.now += 20
        self.measure(0, "8.8.8.8")
        self.quality.query("1.1.1.1", source="ipapi", observation=handle)
        rows = {r["report"]["ip"]: r for r in self.history.page()["entries"]}
        self.assertEqual(list(rows), ["8.8.8.8", "1.1.1.1"])
        self.assertEqual(rows["1.1.1.1"]["nodes"], [])
        self.assertEqual(len(rows["8.8.8.8"]["nodes"]), 1)
        self.assertEqual(rows["1.1.1.1"]["expires"] + 20, rows["8.8.8.8"]["expires"])

    def test_failed_request_and_partial_retry_preserve_valid_report(self):
        handle, original = self.measure(0)
        self.now += 100
        self.quality.query(original["ip"])
        self.now += 100
        self.quality.query(original["ip"], source="ipapi", observation=handle)
        row, = self.history.page()["entries"]
        self.assertEqual(row["kind"], "manual")
        self.assertEqual(row["expires"], original["history"]["expires"] + 100)
        self.assertEqual(row["nodes"][0]["expires"], original["history"]["expires"])
        self.quality.reports.clear()
        self.lookup.side_effect = lambda *a, **kw: {"state": "timeout"}
        self.assertIn("history_error", self.quality.query(original["ip"]))
        self.assertEqual(self.history.page()["entries"], [row])

    def test_ipv6_normalization_and_storage_errors(self):
        self.quality.query("2606:4700:4700:0:0:0:0:1111")
        self.now += 10
        latest = self.quality.query("2606:4700:4700::1111")
        row, = self.history.page()["entries"]
        self.assertEqual(row["id"], latest["history"]["id"])
        with patch.object(self.history, "save", side_effect=sqlite3.OperationalError("secret")):
            report = self.quality.query("8.8.8.8")
        self.assertIn("history_error", report)
        self.assertNotIn("secret", json.dumps(report))
        self.assertEqual(self.history.page()["entries"], [row])

    def test_paging_and_risk_evidence(self):
        for i in range(ip_history.PAGE_SIZE + 2):
            report = {"ip": f"192.0.2.{i+1}", "checked_at": util.iso(), "providers": [
                {"id": "ipapi", "state": "ok", "signals": {"proxy": True}}]}
            self.history.save(report)
        report["providers"] = [{"id": "ipapi", "state": "timeout"}, {"id": "ripe", "state": "ok"}]
        self.assertEqual(self.history.save(report)["pending"], {"ipapi": ["proxy"]})
        report["providers"][0].update(state="ok", signals={"proxy": False})
        self.assertFalse(self.history.save(report)["pending"])
        page = self.history.page()
        tail = self.history.page(page["before"])
        self.assertEqual(len(page["entries"]), ip_history.PAGE_SIZE)
        self.assertIsNone(tail["before"])
        self.assertEqual(len({r["id"] for r in page["entries"] + tail["entries"]}), ip_history.PAGE_SIZE + 2)
