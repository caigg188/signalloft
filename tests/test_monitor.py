import contextlib
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from signalloft import monitor
from signalloft.state import StateStore


class MonitorTest(unittest.TestCase):
    @mock.patch("signalloft.monitor.tg_channel.alert", return_value=True)
    @mock.patch("signalloft.monitor.ephemeral_proxy")
    @mock.patch("signalloft.monitor.resolve_node")
    @mock.patch("signalloft.monitor.run_checks_via")
    def test_only_same_selected_connection_can_close_an_incident(self, check, resolve, proxy, alert):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = {"paths": {"state_dir": tmp.name}, "monitor": {"retry_delay_seconds": 0},
               "server": {"sub_token": "offline-monitor-sample"}}
        store = StateStore(cfg)
        store.update(lambda state: state.update(profile_hash="sample-version"))

        def selected(password):
            return SimpleNamespace(name="same", source_label="label", source_id="source", region="日本",
                                   proxy={"type": "ss", "server": "test.invalid", "port": 443,
                                          "password": password}), "clash-api"

        a, b = selected("sensitive"), selected("replacement")
        fallback = (b[0], "preferred")

        def run(ok, before, after=None):
            check.return_value = {"ok": ok, "issues": [], "services": []}
            resolve.side_effect = [before, after or before]
            proxy.return_value = contextlib.nullcontext("mock")
            return monitor.run_check(cfg, store)

        run(False, a)
        first = alert.call_args.args[2]
        self.assertNotIn("sensitive", str(alert.call_args))
        self.assertNotIn(first, json.dumps(store.state["check"]))
        for ok, before, after in [(True, fallback, None), (False, fallback, None), (True, a, b), (True, a, fallback)]:
            self.assertTrue(run(ok, before, after)["reference_only"])
            self.assertTrue(store.check_history()[0]["reference_only"])
            self.assertTrue(store.state["check"]["alerted"])
        run(True, b)
        self.assertEqual(alert.call_count, 1)
        run(False, b)
        second = alert.call_args.args[2]
        self.assertNotEqual(first, second)
        run(True, a)
        self.assertEqual(alert.call_args.args[2:4], (first, True))
        self.assertTrue(store.state["check"]["alerted"])
        run(True, b)
        self.assertEqual(alert.call_args.args[2:4], (second, True))
        self.assertFalse(store.state["check"]["alerted"])
        self.assertFalse(store.check_history()[0]["reference_only"])
        self.assertEqual(store.check_history()[0]["profile_version"], "sample-version")
        self.assertEqual(alert.call_count, 4)

    @mock.patch("signalloft.monitor.tg_channel.alert")
    def test_legacy_outage_has_no_automatic_recovery_target(self, alert):
        store = SimpleNamespace(state={"check": {"alerted": True, "last_alert_at": "old"}})
        monitor._maybe_alert({}, store, {"ok": True}, store.state["check"], target="new")
        alert.assert_not_called()

    def test_retry_replaces_initial_failure_including_on_recovery(self):
        node = SimpleNamespace(name="node", source_label="test", region="台湾")
        first = {"ok": False, "issues": ["first"], "services": []}
        for ok in (True, False):
            second = {"ok": ok, "issues": [] if ok else ["second"], "services": []}
            with (mock.patch.object(monitor, "resolve_node", return_value=(node, "mock")),
                  mock.patch.object(monitor, "ephemeral_proxy", return_value=contextlib.nullcontext("mock")),
                  mock.patch.object(monitor, "run_checks_via", side_effect=[first, second]) as check,
                  mock.patch.object(monitor, "_maybe_alert") as alert):
                result = monitor.run_check({"monitor": {"retry_delay_seconds": 0}}, None, dry_run=True)
            self.assertEqual(check.call_count, 2)
            self.assertEqual(check.call_args_list, [mock.call("mock", "TW")] * 2)
            self.assertTrue(result["retried"])
            self.assertIs(result["ok"], ok)
            self.assertNotIn("first", result["issues"])
            alert.assert_not_called()

    def test_geo_checks_the_chosen_node_region(self):
        for code in ("US", "JP", "TW", "SG"):
            rows = [{"source": name, "ip": "192.0.2.1", "country": code} for name in ("a", "b")]
            self.assertEqual(monitor.check_geo(rows, [], code), [])
            self.assertEqual(monitor.check_geo(rows, [], ""), [])
            wrong = "JP" if code == "US" else "US"
            self.assertIn("出口地区不符", monitor.check_geo(rows, [], wrong)[0])

    def test_geo_cn_and_mismatch(self):
        rows = [
            {"source": "a", "ip": "192.0.2.1", "country": "US"},
            {"source": "b", "ip": "192.0.2.2", "country": "HK"},
        ]
        issues = monitor.check_geo(rows, [])
        self.assertTrue(any("送中" in i for i in issues))
        self.assertTrue(any("不一致" in i for i in issues))

    def test_service_redirect_and_captcha(self):
        def fake_fetch(url, opener, timeout=20, read_limit=400000):
            if "search" in url:
                return {"status": 200, "url": "https://www.google.com/search?q=test", "body": "unusual traffic captcha", "error": ""}
            if url == "https://www.google.com/":
                return {"status": 200, "url": "https://www.google.com.hk/", "body": "", "error": ""}
            return {"status": 200, "url": url, "body": "", "error": ""}
        with mock.patch.object(monitor, "fetch", side_effect=fake_fetch):
            issues, results = monitor.check_services("http://127.0.0.1:1")
        self.assertTrue(any("跳转到" in i for i in issues))
        self.assertTrue(any("验证码" in i for i in issues))
        self.assertEqual(len(results), len(monitor.SERVICES))


if __name__ == "__main__":
    unittest.main()
