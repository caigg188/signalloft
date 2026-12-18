import datetime as dt
import json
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
                          (row(10), row(0, name="duplicate-port")), (row(10), row(10)), (row(1),)):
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

    def test_failed_or_cleared_comparison_never_replaces_official_history(self):
        cfg = {"paths": {"state_dir": str(self.root)}}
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
                return {r["id"]: r["up"] for r in service.report("range=day", False)["meters"]}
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
