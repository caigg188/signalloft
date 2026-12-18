import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from signalloft import sites
from signalloft.site_diagnostics import CUSTOM_GROUP, SiteDiagnostics


class SiteDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = {"paths": {"state_dir": tmp.name}, "clash": {"mixed_port": 7897}}
        self.now = 1_800_000_000.0
        self.service = SiteDiagnostics(self.cfg, now=lambda: self.now)

    def result(self, state="normal", **extra):
        return {"ok": True, "available": state == "normal", "state": state, "status": 200,
                "stage": "headers", "elapsed": 12, "route": None,
                "checked_at": self.service._iso(self.now), "retry_after": 0, **extra}

    def settings_and_eligible(self):
        with closing(self.service._connect()) as db:
            return self.service._read_settings(db), self.service._eligible(self.service._catalog(db))

    def read_history(self, key):
        return self.service.snapshot()["history"][key]

    def wait_for(self, predicate, timeout=2):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(.01)
        return False

    def test_default_enabled_persists_across_restart(self):
        snap = self.service.snapshot()
        self.assertEqual(snap["settings"]["enabled"], True)
        self.assertEqual(snap["settings"]["interval_minutes"], 60)
        self.assertEqual(snap["settings"]["interval_options"], [30, 60, 120, 360])
        self.assertTrue(snap["settings"]["next_at"])
        self.assertEqual(len(snap["sites"]), 18)
        self.assertEqual(len({row["group"] for row in snap["sites"]}), 6)
        self.assertEqual(len(snap["history"]), 18)

        self.service.update_settings(False, 120)
        again = SiteDiagnostics(self.cfg, now=lambda: self.now).snapshot()
        self.assertEqual(again["settings"]["enabled"], False)
        self.assertEqual(again["settings"]["interval_minutes"], 120)
        self.assertIsNone(again["settings"]["next_at"])

        for enabled, interval in ((1, 60), (True, 45), (True, True)):
            with self.assertRaises(ValueError):
                self.service.update_settings(enabled, interval)

    def test_custom_sites_are_validated_and_persist(self):
        bad_urls = ["", "http://example.com", "https://localhost", "https://8.8.8.8",
                    "https://[::1]", "https://a.local", "https://exa mple.com",
                    "https://example.com:8443", "https://user:pass@example.com",
                    "https://example.com/?q=1", "https://example.com/#part",
                    "https://example.com/" + "a" * 301]
        for value in bad_urls:
            with self.subTest(url=value), self.assertRaises(ValueError):
                self.service.add_site("测试", value, True)

        snap = self.service.add_site(" Notion ", "notion.so", True)
        added = snap["sites"][-1]
        self.assertTrue(added["id"].startswith("custom_"))
        self.assertEqual(added["name"], "Notion")
        self.assertEqual(added["group"], CUSTOM_GROUP)
        self.assertEqual((added["host"], added["path"], added["custom"]), ("notion.so", "/", True))
        self.assertEqual(len(snap["sites"]), 19)
        with self.assertRaisesRegex(ValueError, "已经在列表"):
            self.service.add_site("副本", "https://notion.so/", True)

        snap = self.service.add_site("Example", "HTTPS://Example.COM/Health", False)
        example = snap["sites"][-1]
        self.assertEqual((example["host"], example["path"], example["auto"]), ("example.com", "/Health", False))
        self.assertEqual({s["id"] for s in self.service.snapshot()["sites"] if s["group"] == CUSTOM_GROUP},
                         {added["id"], example["id"]})

        snap = self.service.set_auto(example["id"], True)
        self.assertTrue(next(s for s in snap["sites"] if s["id"] == example["id"])["auto"])
        snap = self.service.remove_site(example["id"])
        self.assertNotIn(example["id"], {s["id"] for s in snap["sites"]})
        self.assertNotIn(example["id"], snap["history"])
        with self.assertRaises(ValueError):
            self.service.remove_site(example["id"])

    def test_round_plan_rotates_groups_and_slots_are_spaced(self):
        self.service.add_site("Notion", "https://notion.so/", True)
        settings, eligible = self.settings_and_eligible()
        self.assertEqual(len(eligible), 19)
        plan = self.service._round_plan(0, eligible)
        self.assertEqual(len({s["id"] for s in plan}), 19)
        self.assertEqual(len({s["group"] for s in plan[:7]}), 7)
        self.assertNotEqual(self.service._round_plan(1, eligible)[0]["id"], plan[0]["id"])

        anchor = settings["anchor_at"]
        step = 60 * 60 / 19
        first = self.service._slot_at(anchor + .01, settings, eligible)
        second = self.service._slot_at(anchor + step + .01, settings, eligible)
        self.assertEqual(first["key"], plan[0]["id"])
        self.assertEqual(second["key"], plan[1]["id"])
        self.assertAlmostEqual(second["due_at"] - first["due_at"], step, delta=21)

    def test_tick_runs_one_due_slot_and_skips_missed_slots(self):
        settings, eligible = self.settings_and_eligible()
        anchor = settings["anchor_at"]
        step = 60 * 60 / len(eligible)
        calls = []
        done = threading.Event()

        def runner(key):
            calls.append(key)
            done.set()
            return self.result()

        slot = self.service._slot_at(anchor + .01, settings, eligible)
        self.now = slot["due_at"] + .01
        with patch.object(self.service, "_port_ready", return_value=True):
            self.assertTrue(self.service.tick(runner))
        self.assertTrue(done.wait(2))
        self.assertTrue(self.wait_for(lambda: len(self.read_history(slot["key"])) == 1))
        saved = self.read_history(slot["key"])[0]
        self.assertEqual((saved["state"], saved["trigger"]), ("normal", "auto"))

        with patch.object(self.service, "_port_ready", return_value=True):
            self.assertFalse(self.service.tick(runner))  # same slot is never repeated

        later_at = anchor + 4 * step + .01
        later = self.service._slot_at(later_at, settings, eligible)
        self.now = later["due_at"] + .01
        done.clear()
        with patch.object(self.service, "_port_ready", return_value=True):
            self.assertTrue(self.service.tick(runner))
        self.assertTrue(done.wait(2))
        self.assertTrue(self.wait_for(lambda: len(self.read_history(later["key"])) == 1))
        self.assertEqual(calls, [slot["key"], later["key"]])
        for skipped in eligible:
            if skipped["id"] not in {slot["key"], later["key"]}:
                self.assertEqual(self.read_history(skipped["id"]), [])

    def test_unavailable_proxy_is_not_recorded_and_retry_after_is_respected(self):
        settings, eligible = self.settings_and_eligible()
        slot = self.service._slot_at(settings["anchor_at"] + .01, settings, eligible)
        self.now = slot["due_at"] + .01
        called = []
        with patch.object(self.service, "_port_ready", return_value=False):
            self.assertFalse(self.service.tick(lambda key: called.append(key) or self.result()))
        self.assertEqual(called, [])
        self.assertEqual(self.read_history(slot["key"]), [])

        self.service.record(slot["key"], self.result(state="limited", available=False, retry_after=600), "auto")
        with patch.object(self.service, "_port_ready", return_value=True):
            self.assertFalse(self.service.tick(lambda key: called.append(key) or self.result()))
        self.assertEqual(called, [])

    def test_history_keeps_latest_24_and_prunes_old_rows(self):
        for index in range(30):
            self.service.record("baidu", self.result(seq=index), "auto")
        rows = self.read_history("baidu")
        self.assertEqual([r["seq"] for r in rows], list(range(6, 30)))
        self.assertEqual(len(rows), 24)
        self.service.record("baidu", self.result(state="proxy"), "auto")
        self.assertEqual(len(self.read_history("baidu")), 24)
        self.now += 8 * 24 * 60 * 60
        self.service.record("baidu", self.result(seq=99), "auto")
        self.assertEqual([r["seq"] for r in self.read_history("baidu")], [99])

    def test_manual_check_records_trigger_and_scheduler_is_independent_of_sources(self):
        from signalloft.scheduler import Scheduler
        self.service.record("yt", self.result(trigger="manual"), "manual")
        self.assertEqual(self.read_history("yt")[-1]["trigger"], "manual")

        scheduler = Scheduler({"paths": {"state_dir": self.cfg["paths"]["state_dir"]}}, Mock(state={}),
                              Mock(running=True), Mock(), site_diagnostics=self.service, site_runner=Mock())
        with patch("signalloft.scheduler.load_sources", return_value=[]), \
                patch.object(self.service, "tick") as tick:
            scheduler.tick()
        tick.assert_called_once_with(scheduler.site_runner)


if __name__ == "__main__":
    unittest.main()
