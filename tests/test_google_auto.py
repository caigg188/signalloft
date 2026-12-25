import contextlib
import unittest
from types import SimpleNamespace
from unittest import mock

from signalloft import google_auto, util


class FakeStore:
    def __init__(self, state=None):
        self.state = state or {}

    def update(self, mutate):
        mutate(self.state)
        return self.state


class GoogleAutoTest(unittest.TestCase):
    def test_due_uses_interval_and_checked_at(self):
        store = FakeStore({"google_auto": {"checked_at": util.iso()}})
        self.assertFalse(google_auto.due({}, store))
        self.assertTrue(google_auto.due({"google_auto": {"interval_hours": 0}}, store))
        self.assertFalse(google_auto.due({"google_auto": {"enabled": False}}, FakeStore({})))
        self.assertTrue(google_auto.due({}, FakeStore({})))

    def test_candidate_nodes_are_published_low_multiplier_proxies_in_three_regions(self):
        nodes = {
            "us-ok": SimpleNamespace(name="us-ok", region_group="美国", protocol="vless", multiplier=1),
            "us-paid": SimpleNamespace(name="us-paid", region_group="美国", protocol="vless", multiplier=2),
            "us-direct": SimpleNamespace(name="us-direct", region_group="美国", protocol="direct", multiplier=1),
            "jp-ok": SimpleNamespace(name="jp-ok", region_group="日本", protocol="vless", multiplier=1),
            "sg-ok": SimpleNamespace(name="sg-ok", region_group="新加坡", protocol="vless", multiplier=1),
            "tw-ok": SimpleNamespace(name="tw-ok", region_group="台湾", protocol="vless", multiplier=1),
            "unpublished": SimpleNamespace(name="unpublished", region_group="美国", protocol="vless", multiplier=1),
        }
        store = FakeStore({"usage_index": {"owners": {name: "source" for name in nodes if name != "unpublished"}}})
        with mock.patch.object(google_auto.monitor, "load_registry", return_value=nodes):
            found = google_auto.candidate_nodes({"ai": {"max_auto_multiplier": 1}}, store)
        self.assertEqual([node.name for node in found["美国"]], ["us-ok"])
        self.assertEqual([node.name for node in found["日本"]], ["jp-ok"])
        self.assertEqual([node.name for node in found["新加坡"]], ["sg-ok"])

    @mock.patch.object(google_auto.monitor, "run_checks_via")
    @mock.patch.object(google_auto.monitor, "ephemeral_proxy")
    @mock.patch.object(google_auto, "candidate_nodes")
    def test_scan_stores_eligible_only_for_passing_nodes(self, candidates, proxy, check):
        us_ok = SimpleNamespace(name="us-ok", region="美国")
        us_bad = SimpleNamespace(name="us-bad", region="美国")
        sg_ok = SimpleNamespace(name="sg-ok", region="新加坡")
        candidates.return_value = {"美国": [us_ok, us_bad], "日本": [], "新加坡": [sg_ok]}
        proxy.return_value = contextlib.nullcontext("mock")
        check.side_effect = [
            {"ok": True, "issues": []},
            {"ok": False, "issues": ["google.com: 被跳转到 www.google.com.hk（疑似送中）"]},
            {"ok": True, "issues": []},
        ]
        store = FakeStore()
        result = google_auto.scan({}, store)
        self.assertEqual(result["eligible"]["美国"], ["us-ok"])
        self.assertEqual(result["eligible"]["日本"], [])
        self.assertEqual(result["eligible"]["新加坡"], ["sg-ok"])
        self.assertFalse(result["results"]["us-bad"]["ok"])
        self.assertIn("疑似送中", result["results"]["us-bad"]["issues"][0])
        self.assertEqual(store.state["google_auto"], result)
        self.assertEqual(check.call_args.kwargs["service_names"], google_auto.GOOGLE_SERVICES)


if __name__ == "__main__":
    unittest.main()
