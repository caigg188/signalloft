import datetime as dt
import json
import sqlite3
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from signalloft import usage, usage_compare as compare, usage_meter as m, usage_store as db, util
from signalloft.state import StateStore

ALL = dict.fromkeys(db.DEFAULTS, True)
INDEX = ({"Proxy": "private-source"}, {"Group"})
START = int(dt.datetime(2026, 1, 1, tzinfo=util.TZ).timestamp() * 1000)


def row(rx=0, tx=0, *, name="private-id", port="45701", start=1, inner=False,
        site="www.sensitive.example.org", node="Proxy", process=""):
    return {"id": name, "start": dt.datetime.fromtimestamp((START+start)/1000, util.TZ).isoformat(),
            "download": rx, "upload": tx, "chains": [node, "Group"],
            "metadata": {"network": "tcp", "type": "Inner" if inner else "HTTPS",
                         "sourceIP": "127.0.0.1", "inboundPort": "7897", "sourcePort": port,
                         "host": site, "process": process}}


def snapshot(down, up, *entries):
    return {"downloadTotal": down, "uploadTotal": up, "connections": list(entries)}


class WriterTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cfg = {"paths": {"state_dir": str(self.root)}}
        service = self.service = usage.Usage(cfg, StateStore(cfg))
        db.initialize(service.path)
        db.update_config(service.path, ALL, None)
        self.enterContext(patch.object(usage, "millis", side_effect=lambda: START + self.t * 1000))
        self.enterContext(patch.object(usage.time, "monotonic", side_effect=lambda: 100 + self.t))
        self.enterContext(patch.object(m, "physical_ports", return_value={}))
        self.enterContext(patch.object(m, "load_index", return_value=INDEX))
        self.request = self.enterContext(patch.object(usage.clash_api, "request_with_session"))
        self.lookup = self.enterContext(patch.object(m, "client_processes", return_value={"45701": "Client"}))
        self.tick(0, 0, 0)

    def tick(self, t, down, up, *rows, session="A"):
        self.t = t
        self.request.return_value = snapshot(down, up, *rows), session
        self.service.tick()

    def report(self):
        return self.service.report("range=day", False)

    def test_default_writer_moves_only_matching_app_bytes_even_on_idle_confirmation(self):
        svc = self.service
        with patch.object(m, "changes", side_effect=AssertionError("unexpected legacy accounting")):
            for t in (2, 4, 6, 8):
                n = min(t, 6)
                self.tick(t, 12*n, 3*n, row(10*n, 2*n), row(2*n, n, name="b", node="DIRECT", port="45702"),
                          row(20*n, n, name="dns", port="", inner=True))
        self.assertEqual((self.request.call_count, self.lookup.call_count), (5, 1))
        self.assertEqual(self.report()["reassigned_app_bytes"], 0)
        svc.flush(START+8000)
        report = self.report()
        self.assertEqual((report["algorithm"], report["conflicts"], report["reassigned_app_bytes"]), ("v2", 0, 72))
        self.assertCountEqual(report["meters"], [{"id": "s:private-source", "down": 60, "up": 12},
                                                 {"id": m.DIRECT, "down": 12, "up": 6}])
        for rank in report["ranks"].values():
            self.assertEqual((rank["down"], rank["up"]), (72, 18))
        self.assertEqual(report["ranks"]["site"]["identified"], 90)
        self.assertEqual(report["ranks"]["app"]["rows"], [
            {"name": "Client", "parts": [{"id": "s:private-source", "down": 60, "up": 12}]},
            {"name": "", "parts": [{"id": m.DIRECT, "down": 12, "up": 6}]}])
        svc.change("clear", {"dimension": "app", "confirm": True})
        self.assertEqual(self.report()["reassigned_app_bytes"], 0)
        self.assertFalse(self.report()["ranks"]["app"]["rows"])

    def test_direction_conflict_trial_and_lost_commit_ack_do_not_duplicate_transfers(self):
        svc = self.service
        svc.trial = compare.Comparison(self.root / "comparison.json", {"status": "armed", "armed": START})
        self.tick(2, 0, 0)
        self.tick(4, 100, 10, row(100, 12, start=3000))
        self.tick(6, 105, 13, row(105, 15, start=3000, process="Client"))
        self.assertEqual(compare.summary(svc.trial.data)["new"]["app"], 108)
        commit = svc.batch.commit
        def lost(*args, **kwargs):
            commit(*args, **kwargs)
            raise sqlite3.OperationalError("lost ack")
        with patch.object(svc.batch, "commit", side_effect=lost), self.assertRaises(sqlite3.OperationalError):
            svc.flush(START+6000)
        svc.flush(START+6001)
        report = self.report()
        self.assertEqual((report["conflicts"], report["reassigned_app_bytes"]), (1, 100))
        apps = report["ranks"]["app"]
        self.assertEqual((apps["down"], apps["up"], apps["identified"]), (105, 13, 108))
        self.assertEqual(apps["rows"][1]["parts"], [{"id": m.UNKNOWN, "down": 0, "up": 10}])

    def test_flush_session_change_and_disabled_helper_never_relabel_history(self):
        svc = self.service
        self.tick(2, 10, 0, row(10))
        svc.flush(START+2000)
        self.assertFalse(svc.attribution.pending)
        self.tick(4, 20, 0, row(20))
        self.tick(6, 20, 0, row(20), session="B")
        self.tick(8, 25, 0, row(25, process="Client"), session="B")
        svc.change("settings", dict(ALL, helper=False))
        self.tick(10, 25, 0, row(25))
        self.tick(12, 30, 0, row(30))
        self.tick(14, 30, 0, row(30, process="Client"))
        svc.flush(START+14000)
        apps = self.report()["ranks"]["app"]
        self.assertEqual((apps["down"], apps["identified"]), (30, 5))

    def test_legacy_diagnostic_failure_does_not_interrupt_the_writer(self):
        svc = self.service
        svc.trial = compare.Comparison(self.root / "comparison.json", {"status": "armed", "armed": START})
        self.tick(2, 0, 0)
        with patch.object(m, "changes", side_effect=ValueError), self.assertLogs("signalloft.usage"):
            self.tick(4, 10, 3, row(10, 3, start=3000))
        self.assertIsNone(svc.trial)
        self.tick(6, 10, 3, row(10, 3, start=3000, process="Client"))
        svc.flush(START+6000)
        self.assertEqual(self.report()["reassigned_app_bytes"], 13)

    def test_transfer_is_atomic_scoped_to_route_and_respects_hourly_label_cap(self):
        batch, labels = self.service.batch, self.service.labels
        batch.dim[START, "app", "", "direct"] = [100, 20]
        batch.dim[START, "app", "", "unknown"] = [2, 1]
        valid = ("k", "direct", "Client", 60, 10)
        for invalid in (("k2", "direct", "Other", 41, 0), ("k3", "unknown", "Other", 0, 2)):
            self.assertFalse(batch.assign_apps(START, [valid, invalid], labels))
        self.assertFalse(batch.assign_apps(START + m.HOUR, [valid], labels))
        self.assertEqual((len(batch.dim), batch.reassigned), (2, 0))
        self.assertFalse(labels[START, "app"])
        labels[START, "app"].update(str(i) for i in range(192))
        self.assertTrue(batch.assign_apps(START, [valid], labels))
        self.assertEqual(batch.dim[START, "app", "", "direct"], [40, 10])
        self.assertEqual(batch.dim[START, "app", m.OTHER, "direct"], [60, 10])


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "comparison.json"
        self.new()

    def new(self, start=START):
        self.trial = compare.Comparison(self.path, {"status": "armed", "armed": start})
        self.prev = None
        self.start = start
        self.sample(0, 0, 0)

    def sample(self, seconds, d, u, *rows, session="A", help_name="", names=None):
        now = self.start + seconds*1000
        raw = snapshot(d, u, *rows)
        helpers = {(key, c.port): help_name for key, c in self.prev.live.items()} if self.prev and help_name else {}
        cur = m.frame(raw, now, seconds, session, ALL, INDEX, self.prev, helpers)
        parts = m.changes(self.prev, cur)[0] if m.continuous(self.prev, cur, 6) else None
        active = self.trial.observe(now, self.prev, cur, raw, INDEX, parts, 100,
                                    [names] if names is not None else [], 11)
        self.prev = cur
        return active

    def bucket(self, name):
        return sum((Counter(b.get(name, {}))
                    for b in self.trial.data["hours"].values()), Counter())

    def test_dns_direction_conflict_and_unassigned_internal_budget(self):
        self.sample(2, 4096, 4096, row(4096, 4096), row(0, 37, name="dns", inner=True, port="", site=""))
        old, new = self.bucket("old_up"), self.bucket("new_up")
        self.assertEqual((old["unknown"], old["over"], old["conflict"]), (4096, 37, 4096))
        self.assertEqual((new["unknown"], new["site"], new["inner_seen"]), (0, 4096, 37))
        self.assertEqual(self.bucket("old_down")["site"], 4096)
        self.sample(4, 4096, 4116, row(4096, 4096), row(0, 57, name="dns", inner=True, port="", site=""))
        self.assertEqual((self.bucket("new_up")["gap"], self.bucket("new_up")["total"]), (20, 4116))

    def test_retro_only_accepted_bytes_and_repeated_independent_observation(self):
        self.sample(2, 100, 10, row(100, 11))
        self.sample(4, 130, 11, row(130, 12), help_name="Client")
        self.assertEqual(self.bucket("old_down")["app"], 30)
        self.assertEqual(self.bucket("new_down")["retro"], 100)
        self.assertEqual(self.bucket("new_up")["retro"], 0)
        self.assertEqual(self.bucket("new_up")["conflict"], 10)
        self.sample(6, 150, 11, row(150, 12), names={"45701": "Other"})
        self.assertEqual(self.bucket("checks")["new_app_checked"], 0)
        self.sample(8, 150, 11, row(150, 12))
        stats = self.bucket("checks")
        self.assertEqual((stats["old_app_checked"], stats["new_app_checked"]), (51, 151))
        self.assertEqual((stats["new_app_disagree"], stats["retro_app_disagree"]), (151, 100))
        self.trial.save()
        payload = self.path.read_text()
        report = json.loads(payload)["summary"]
        self.assertEqual(report["new"]["retro_check"]["checked"], 100)
        self.assertEqual(report["new"]["app_check"]["disagree_pct"], 100)
        self.assertEqual(report["old"]["app_check"]["unchecked"], 0)
        for secret in ("Client", "Other", "private-", "45701", "example.org", "127.0.0.1", "Proxy"):
            self.assertNotIn(secret, payload)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_no_retro_for_ambiguous_disappeared_reused_or_moved_socket(self):
        for next_rows in ((), (row(10, name="other", start=3000),),
                          (row(10, start=3000),), (row(10, port="45702"),),
                          (row(10), row(0, name="duplicate-port")), (row(10), row(10)), (row(1),),
                          (row(10), row(name="duplicate"), row(name="duplicate"))):
            with self.subTest(case=str(next_rows)[:100]):
                self.new()
                self.sample(2, 10, 0, row(10))
                self.sample(4, 20, 0, *next_rows, help_name="Client")
                self.assertEqual(self.bucket("new_down")["retro"], 0)
                self.assertFalse(any(at == 2 for pending in self.trial.candidate.pending.values()
                                     for at, _, _ in pending))

    def test_no_transfer_across_flush_hour_expiration_or_reset(self):
        for reason in ("cut", "hour", "timeout", "session", "gap", "rollback"):
            with self.subTest(reason=reason):
                self.new(START-3000 if reason == "hour" else START)
                self.sample(2, 10, 0, row(10, start=-2000 if reason == "hour" else 1))
                if reason == "cut":
                    self.trial.cut()
                if reason == "timeout":
                    for second in (4, 6, 8, 10):
                        self.sample(second, 10, 0, row(10))
                t = {"gap": 10, "timeout": 12}.get(reason, 4)
                self.sample(t, 0 if reason == "rollback" else 10, 0,
                            row(10, start=-2000 if reason == "hour" else 1),
                            session="B" if reason == "session" else "A", help_name="Client")
                self.assertEqual(self.bucket("new_down")["retro"], 0)

    def test_missed_site_reasons_and_route_recheck(self):
        self.sample(2, 106, 0, row(10, site=""), row(20, name="b", site="[::1]:443"),
                    row(30, name="c", site="a.invalid"), row(40, name="d", node="unmapped"))
        v = self.bucket("new_down")
        self.assertEqual([v[x] for x in ("site_no_host", "site_ip", "site_invalid", "site", "site_unobserved",
                                        "gap", "unresolved", "unknown")], [10, 20, 30, 40, 6, 6, 40, 46])
        self.sample(4, 116, 0, row(10, name="new", start=3000))
        self.sample(6, 128, 0, row(22, name="new", start=3000, node="DIRECT", site="other.com"))
        for method in ("old", "new"):
            self.assertEqual(self.bucket("checks")[method+"_route_disagree"], 12)
            self.assertEqual(self.bucket("checks")[method+"_site_disagree"], 12)

    def test_unchecked_is_unknown_and_disappearing_id_cancels_verification(self):
        self.sample(2, 10, 0, row(10))
        self.sample(4, 20, 0, row(20), help_name="Client")
        self.sample(6, 30, 0, row(30), names={"45701": "Other"})
        self.sample(8, 30, 0, row(0, name="another", start=7000))
        value = compare.summary(self.trial.data)["new"]
        self.assertEqual(value["app_check"]["unchecked"], 30)
        self.assertIsNone(value["app_check"]["disagree_pct"])
        self.assertEqual(value["retro_check"]["unchecked"], 10)

    def test_exact_deadline_and_stale_request(self):
        self.sample(86398, 100, 0, row(100))
        self.assertFalse(self.sample(86400, 110, 0, row(110)))
        doc = json.loads(self.path.read_text())
        self.assertEqual(doc["status"], "complete")
        self.assertEqual(doc["summary"]["new"]["total"], 10)
        self.assertEqual(doc["observed_ms"], 2000)
        self.trial = compare.Comparison(self.path, {"status": "armed", "armed": START})
        self.assertFalse(self.sample(1000, 120, 0, row(120)))
        self.assertEqual(self.trial.data["status"], "expired")

    def test_opt_out_and_changed_volume_are_fail_closed(self):
        marker = self.root / "usage-comparison.json"
        cfg = {"paths": {"state_dir": str(self.root)}, "local": {"external_volume": {}}}
        marker.write_text(json.dumps({"directory": str(self.root)}))
        with patch.object(compare.local, "checked_volume", return_value=self.root):
            trial = compare.Comparison.load(cfg)
            with patch.object(compare.os.path, "samestat", return_value=False):
                with self.assertRaises(OSError):
                    trial.cancel()
            self.assertIsNone(compare.Comparison.load(cfg))

    def test_checkpoint_resume_and_deadline_never_extend(self):
        cfg = {"paths": {"state_dir": str(self.root)}, "local": {"external_volume": {}}}
        self.assertIsNone(compare.Comparison.load(cfg))
        (self.root/"usage-comparison.json").write_text(json.dumps({"directory": str(self.root)}))
        self.sample(2, 20, 0, row(20))
        self.trial.save()
        with patch.object(compare.local, "checked_volume", return_value=self.root):
            self.trial = compare.Comparison.load(cfg)
            self.assertEqual(self.trial.data["end"], START + compare.DAY)
            self.prev = None
            self.sample(3, 21, 0, row(21))
            self.sample(5, 25, 0, row(25), help_name="Client")
            self.assertEqual((self.bucket("new_down")["total"], self.bucket("new_down")["retro"]), (24, 0))
            self.assertFalse(self.sample(86401, 150, 0, row(150)))
            self.assertIsNone(compare.Comparison.load(cfg))
            self.assertEqual(json.loads(self.path.read_text())["status"], "complete")
            self.assertEqual(self.trial.data["observed_ms"], 4000)

    def test_failed_or_cleared_comparison_never_replaces_legacy_history(self):
        cfg = {"paths": {"state_dir": str(self.root)}, "usage_algorithm": "legacy"}
        service = usage.Usage(cfg, StateStore(cfg))
        db.initialize(service.path)
        db.update_config(service.path, ALL, None)
        service.trial = compare.Comparison(self.path, {"status": "armed", "armed": START})
        t = 0
        def read(*args, **kwargs):
            return snapshot(100*t, 50*t, row(100*t, 50*t), row(0, t, name="dns", port="", inner=True)), "A"
        with (patch.object(usage, "millis", side_effect=lambda: START + t*1000),
              patch.object(usage.time, "monotonic", side_effect=lambda: 100+t),
              patch.object(m, "physical_ports", return_value={}), patch.object(m, "load_index", return_value=INDEX),
              patch.object(m, "client_processes", return_value={"45701": "Client"}) as lookup,
              patch.object(usage.clash_api, "request_with_session", side_effect=read) as request):
            for t in (0, 2, 4, 6):
                service.tick()
            self.assertEqual((request.call_count, lookup.call_count), (4, 1))
            self.assertEqual(next(iter(service.trial.data["hours"].values()))["new_up"]["unknown"], 0)
            service.flush(START+t*1000)
            def official():
                report = service.report("range=day", False)
                self.assertEqual((report["algorithm"], report["reassigned_app_bytes"]), ("legacy", 0))
                return {r["id"]: r["up"] for r in report["meters"]}
            self.assertEqual(official()[m.UNKNOWN], 300)
            service.change("clear", {"dimension": "app", "confirm": True})
            self.assertIsNone(service.trial)
            self.assertEqual(json.loads(self.path.read_text()), {"status":"cancelled"})
            t = 8  # a clear intentionally starts a fresh baseline
            service.tick()
            service.trial = compare.Comparison(self.path, {"status": "armed", "armed": START})
            with patch.object(service.trial, "save", side_effect=OSError), self.assertLogs("signalloft.usage"):
                t = 10
                service.tick()
            self.assertIsNone(service.trial)
            service.flush(START+t*1000)
            self.assertEqual(official()[m.UNKNOWN], 400)
