import datetime as dt
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from signalloft import reminders as r, telegram, util
from signalloft.scheduler import Scheduler
from signalloft.state import StateStore


class ReminderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = Path(tmp.name) / "fixture"
        self.targets("100001,100002")
        self.src = {"id": "demo", "label": "示例", "url": "https://example.invalid", "refresh_hours": 6}
        self.cfg = {"paths": {"state_dir": tmp.name}, "server": {"ui_token": "isolated"},
                    "tg": {"enabled": True, "env_file": str(self.env)}, "sources": [self.src]}
        self.store = StateStore(self.cfg)
        self.svc = r.Reminders(self.cfg, self.store)
        self.svc.initialize()
        self.refresher = SimpleNamespace(running=False)
        self.now = dt.datetime(2026, 12, 15, 9, tzinfo=util.TZ)
        self.until = self.now.replace(day=22, hour=23, minute=59)
        self.clock = patch("signalloft.util.now", side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        sender = patch("signalloft.telegram.send_private", return_value=("sent", 0))
        self.send = sender.start()
        self.addCleanup(sender.stop)

    def targets(self, raw):
        self.env.write_text(f"TELEGRAM_BOT_TOKEN=1111:demo_only\nTELEGRAM_CHAT_IDS={raw}\n")

    def sample(self, remaining=500, *, sid="demo", expires=True, **fields):
        usage = {"total": 10000, "upload": 2, "download": 9998 - remaining}
        if expires:
            usage["expire"] = int(self.until.timestamp())
        row = {"ok": True, "last_success_at": util.iso(self.now), "usage": usage, **fields}
        self.store.update(lambda state: state["sources"].update({sid: row}))

    def save(self, **settings):
        current = self.svc.info()
        self.svc.change("settings", {"revision": current["revision"],
                                     "settings": {**current["settings"], "enabled": True, **settings}})

    def tick(self):
        self.svc.check(self.refresher)

    def test_first_enable_preview_combines_and_deduplicates_across_restart(self):
        self.sample()
        self.tick()
        prefs = {**r.DEFAULTS, "enabled": True}
        for _ in range(2):
            self.assertEqual(self.svc.preview(prefs)["counts"], [1, 1])
        self.send.assert_not_called()
        self.save()
        self.tick()
        self.assertEqual([c.args[1] for c in self.send.call_args_list], ["100001", "100002"])
        text = self.send.call_args.args[2]
        self.assertIn("7 天后到期，剩余 5%", text)
        self.assertIn("12 月 22 日 23:59", text)
        self.assertIn("12-15 09:00 更新", text)
        self.assertEqual(self.svc.preview(prefs)["counts"], [0, 0])
        self.save(enabled=False)
        self.svc = r.Reminders(self.cfg, self.store)
        self.svc.initialize()
        self.save()
        self.tick()
        self.assertEqual(self.send.call_count, 2)
        self.now += dt.timedelta(days=4)
        self.sample()
        self.tick()
        self.assertEqual(self.send.call_count, 4)
        self.assertIn("3 天后到期", self.send.call_args.args[2])
        self.assertNotIn("剩余", self.send.call_args.args[2])

    def test_calendar_boundary_renewal_and_catchup(self):
        self.now -= dt.timedelta(seconds=1)
        self.sample(501)
        self.save()
        self.tick()
        self.send.assert_not_called()
        self.now += dt.timedelta(seconds=1)
        self.tick()
        self.assertEqual(self.send.call_count, 2)
        self.until += dt.timedelta(days=30)
        self.now += dt.timedelta(days=36)
        self.sample(600)
        self.tick()
        self.assertEqual(self.send.call_count, 4)
        self.assertIn("明天到期", self.send.call_args.args[2])
        self.save(days=[7])
        self.tick()
        self.assertEqual(self.send.call_count, 4)
        self.now = self.until
        self.sample(0)
        self.tick()
        self.assertEqual(self.send.call_count, 4)

    def test_raw_ratio_and_real_recovery(self):
        self.save(expiry=False)
        for pct, count in [(501, 0), (500, 2), (0, 2), (502, 2), (499, 2),
                           (520, 2), (510, 2), (0, 4), (700, 4), (500, 6)]:
            self.now += dt.timedelta(minutes=4)
            self.sample(pct, expires=False)
            self.tick()
            self.tick()  # A single observation cannot count as two recoveries.
            self.assertEqual(self.send.call_count, count)
            if pct == 0 and count == 4:
                self.assertIn("流量已用尽", self.send.call_args.args[2])
        self.save(percent=1)
        self.tick()
        self.save(percent=20)
        self.tick()
        self.assertEqual(self.send.call_count, 6)

    def test_stale_unknown_incomplete_and_independent_sources(self):
        self.save()
        for extra in ({"ok": False}, {"stale": True}, {"last_success_at": None},
                      {"next_refresh_at": util.iso()}, {"last_success_at": util.iso(self.now-dt.timedelta(hours=6))},
                      {"usage": {"upload": 1, "total": 100}}, {"usage": {"total": 0, "expire": 0}},
                      {"usage": {"upload": -1, "download": 1000, "total": 1000}}):
            self.sample(**extra)
            self.tick()
        self.send.assert_not_called()
        self.sample(usage={"expire": int(self.until.timestamp())})
        self.cfg["sources"].append({**self.src, "id": "another", "label": "https://hidden.invalid/x"})
        self.sample(0, sid="another", expires=False)
        self.tick()
        self.assertEqual(self.send.call_count, 4)
        self.assertNotIn("剩余", self.send.call_args_list[0].args[2])
        self.assertNotIn("hidden", self.send.call_args_list[-1].args[2])
        self.assertNotIn("到期", self.send.call_args_list[-1].args[2])

    def test_one_recipient_retry_survives_reordering_and_honors_wait(self):
        self.send.side_effect = [("sent", 0), ("retry", 300), ("sent", 0)]
        self.save()
        self.sample()
        self.tick()
        self.assertEqual(self.svc.info()["last"][1]["state"], "retry")
        self.targets("100002 100001")
        self.now += dt.timedelta(seconds=299)
        self.tick()
        self.assertEqual(self.send.call_count, 2)
        self.now += dt.timedelta(seconds=1)
        self.tick()
        self.assertEqual(self.send.call_count, 3)
        self.assertEqual(self.send.call_args.args[1], "100002")
        self.assertNotIn("100001", json.dumps(self.svc.info()))
        self.assertNotIn("demo_only", self.svc.path.read_bytes().decode(errors="replace"))

    def test_unknown_and_permanent_error_do_not_replay(self):
        self.send.side_effect = [("unknown", 0), ("failed", 0)]
        self.save()
        self.sample()
        self.tick()
        self.now += dt.timedelta(hours=1)
        self.tick()
        self.assertEqual([result["state"] for result in self.svc.info()["last"]], ["unknown", "failed"])
        self.assertEqual(self.send.call_count, 2)

    def test_interrupted_post_is_not_replayed_after_restart(self):
        self.save()
        self.sample()
        self.send.side_effect = RuntimeError("simulated process interruption")
        with self.assertRaises(RuntimeError):
            self.tick()
        self.svc = r.Reminders(self.cfg, self.store)
        self.svc.initialize()
        self.send.side_effect = None
        self.tick()
        self.assertEqual([call.args[1] for call in self.send.call_args_list], ["100001", "100002"])
        self.assertEqual([row["state"] for row in self.svc.info()["last"]], ["unknown", "sent"])

    def test_overlapping_workers_cannot_claim_the_same_message(self):
        other = r.Reminders(self.cfg, self.store)
        self.save()
        self.sample()

        def interleave(*args):
            self.send.side_effect = None
            other.check(self.refresher)
            return "sent", 0

        self.send.side_effect = interleave
        self.tick()
        self.assertEqual([call.args[1] for call in self.send.call_args_list], ["100001", "100002"])

    def test_network_does_not_lock_save_and_rechecks_before_second_account(self):
        def disable(*args):
            self.save(enabled=False)
            return "sent", 0
        self.send.side_effect = disable
        self.save()
        self.sample()
        self.tick()
        self.assertEqual(self.send.call_count, 1)
        self.assertFalse(self.svc.info()["settings"]["enabled"])

    def test_renewal_and_disabled_rule_cancel_obsolete_retries(self):
        self.send.side_effect = [("sent", 0), ("retry", 60)]
        self.sample()
        self.save()
        self.tick()
        self.now += dt.timedelta(minutes=3)
        self.save(traffic=False)
        self.until += dt.timedelta(days=30)
        self.sample()
        self.tick()
        self.assertEqual(self.send.call_count, 2)

    def test_old_closed_receipts_pruned_live_keys_preserved(self):
        self.until += dt.timedelta(days=80)
        self.sample()
        self.save(days=[90])
        self.tick()
        self.now += dt.timedelta(days=31)
        self.sample()
        self.tick()
        self.assertEqual(self.send.call_count, 2)
        self.now += dt.timedelta(days=90)
        self.sample(800, expires=False)
        self.tick()
        self.now += dt.timedelta(days=1)
        self.tick()
        with closing(self.svc.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reminder_receipt").fetchone()[0], 0)

    def test_input_contract_and_one_or_two_private_chats(self):
        for invalid in ({"days": [True]}, {"days": [1, 1]}, {"days": [1, 2, 3, 4]}, {"days": []},
                        {"days": [91]}, {"percent": False}, {"percent": 100}, {"enabled": 1},
                        {"enabled": True, "traffic": False, "expiry": False}, {"chat": "extra"}):
            with self.assertRaises(ValueError):
                r.validate({**r.DEFAULTS, **invalid})
        self.targets("100001")
        self.assertTrue(self.svc.info()["ready"])
        for raw in ("", "1,1", "1,2,3", "1,2,2", "1,-2", "bot,1", "01,2"):
            self.targets(raw)
            self.assertFalse(self.svc.info()["ready"])
            with self.assertRaises(r.Conflict):
                self.save()
        self.send.assert_not_called()

    def test_scheduler_does_not_depend_on_google_or_an_open_browser(self):
        refresher = Mock(running=False)
        refresher.due.return_value = refresher.retry_due.return_value = False
        rules = Mock()
        rules.due.return_value = False
        svc = Mock()
        scheduler = Scheduler(self.cfg, self.store, refresher, rules, reminders=svc)
        scheduler.tick()
        svc.start.assert_called_once_with(refresher)
        refresher.running = True
        scheduler.tick()
        self.assertEqual(svc.start.call_count, 1)


class TransportTest(unittest.TestCase):
    @patch("signalloft.telegram.http.client.HTTPSConnection")
    def test_receipt_limit_and_ambiguous_response(self, https):
        conn = https.return_value
        response = conn.getresponse.return_value
        proxy = "http://127.0.0.1:1"
        for code, data, expected in [
            (200, b'{"ok": true}', ("sent", 0)), (200, b'{}', ("unknown", 0)),
            (502, b'bad gateway', ("unknown", 0)), (403, b'{"ok":false}', ("failed", 0)),
            (429, b'{"ok":false,"parameters":{"retry_after":180}}', ("retry", 180)),
            (500, b'{"ok":false}', ("retry", 0))]:
            response.status = code
            response.read.return_value = data
            self.assertEqual(telegram.send_private("fake", "1", "测试", proxy), expected)
        conn.getresponse.side_effect = TimeoutError()
        self.assertEqual(telegram.send_private("fake", "1", "测试", proxy), ("unknown", 0))
        conn.connect.side_effect = ConnectionRefusedError()
        self.assertEqual(telegram.send_private("fake", "1", "测试", proxy), ("retry", 0))
        self.assertEqual(conn.request.call_count, 7)
        conn.set_tunnel.assert_called_with("api.telegram.org", 443)
