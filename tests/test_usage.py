import datetime as dt
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from signalloft import usage, usage_meter as m, usage_store as db, util
from signalloft.state import StateStore

ALL = dict.fromkeys(db.DEFAULTS, True)
INDEX = ({"A1": "a", "B1": "b", "duplicate": ""}, {"AI", "US"})
MID = int(dt.datetime(2026, 12, 1, tzinfo=util.TZ).timestamp()*1000)


def iso(ms):
    return dt.datetime.fromtimestamp(ms/1000, util.TZ).isoformat()


def conn(name, rx, tx, start=MID-300000, node="A1", port="45100"):
    return {"id": name, "start": iso(start), "download": rx, "upload": tx,
            "chains": [node, "US", "AI"],
            "metadata": {"network": "tcp", "sourceIP": "127.0.0.1", "sourcePort": port,
                         "inboundPort": "7897", "host": "private.example.co.uk"}}


def data(rx, tx, *rows):
    return {"downloadTotal": rx, "uploadTotal": tx, "connections": list(rows)}


def sample(t, d, prev=None, helpers=None):
    return m.frame(d, MID+t, t/1000, "same", ALL, INDEX, prev, helpers)


class MeterTest(unittest.TestCase):
    def test_cutover_and_short_connections(self):
        a = sample(-1000, data(5000, 1000, conn("old", 710, 90)))
        b = sample(1000, data(5201, 1042, conn("old", 810, 116, node="B1"),
                               conn("b", 60, 10, MID, "B1"), conn("d", 15, 2, MID, "DIRECT")), a)
        pairs, bad = m.changes(a, b)
        self.assertFalse(bad)
        self.assertEqual([{k[0]: n for k, n in c.items()} for c in pairs],
                         [{"s:a": 100, "s:b": 60, "direct": 15, "unknown": 26},
                          {"s:a": 26, "s:b": 10, "direct": 2, "unknown": 4}])
        steps = list(m.hourly(a.wall, b.wall, pairs))
        self.assertEqual([[p.total() for p in row[2]] for row in steps], [[100, 21], [101, 21]])
        self.assertEqual(steps[0][1], MID)
        for i in range(2):
            self.assertEqual(steps[0][2][i]+steps[1][2][i], pairs[i])

    def test_session_gap_reset_counter_and_recognition(self):
        a = sample(0, data(500, 500))
        self.assertFalse(m.continuous(None, a, 6))
        for t, rx in ((0, 500), (7000, 500), (2000, 100)):
            self.assertFalse(m.continuous(a, sample(t, data(rx, 600)), 6))
        b = sample(2000, data(600, 600, conn("missing", 100, 10)))
        self.assertEqual(next(iter(m.changes(a, b)[0][0]))[0], "unknown")
        b.session = "changed"
        self.assertFalse(m.continuous(a, b, 6))
        b.session, b.mono = "same", 5.9
        self.assertFalse(m.continuous(a, b, 6))
        self.assertIsNone(sample(1000, data(-1, 0)))

    def test_non_atomic_snapshot_only_loses_one_direction(self):
        a = sample(0, data(0, 0))
        b = sample(2000, data(99, 2, conn("new", 100, 2, MID+1)), a)
        (rx, tx), bad = m.changes(a, b)
        self.assertTrue(bad)
        self.assertEqual([rx.total(), tx.total()], [99, 2])
        self.assertEqual([next(iter(p))[0] for p in (rx, tx)], ["unknown", "s:a"])

    def test_ambiguous_routes(self):
        for chain in ([], ["unknown"], ["A1", "B1"], ["duplicate"], ["AI"], ["DIRECT", "A1"]):
            self.assertEqual(m.resolve(chain, INDEX)[0], "unknown")
        self.assertEqual(m.resolve(["A1", "US", "AI"], INDEX), ("s:a", "A1", "AI"))

    def test_site_and_app_redaction(self):
        self.assertEqual(m.website("a.B.Example.co.uk."), "example.co.uk")
        self.assertEqual(m.website("private.example.com:443"), "example.com")
        self.assertEqual(m.website("sub.example.github.io"), "example.github.io")
        for invalid in ("127.0.0.1", "fe80::1", "mac.local", "local", "local.lan", "t.invalid",
                        "foo.com/secret", "x@example.net", "bob.home.arpa", "file:///etc", "host.com?q"):
            self.assertFalse(m.website(invalid))
        self.assertEqual(m.native_app({"processPath": "/example/user/Tools/Foo.app/Contents/MacOS/Foo Helper"}), "Foo")
        self.assertFalse(m.native_app({"process": "/example/private/binary"}))

    @patch("signalloft.network._run")
    def test_helper_stable_client_only(self, run):
        run.return_value = ("p10\ncClient\nn127.0.0.1:45100->127.0.0.1:7897\n"
                            "p11\ncProxy\nn127.0.0.1:7897->127.0.0.1:45100\n")
        a = sample(0, data(0, 0, conn("a", 0, 0)))
        matches = m.match_helpers(a)
        for name, port, app in [("a", "45100", "Client"), ("b", "45100", ""), ("a", "45000", "")]:
            b = sample(2000, data(1, 1, conn(name, 1, 1, port=port)), a, matches)
            self.assertEqual(next(iter(b.live.values())).app, app)
        run.return_value += "p12\ncOther\nn127.0.0.1:45100->127.0.0.1:7897\n"
        self.assertFalse(m.match_helpers(a))
        run.reset_mock()
        self.assertFalse(m.match_helpers(a, {(k, c.port) for k, c in a.live.items()}))
        run.assert_not_called()

    @patch("signalloft.network._run")
    def test_physical_interfaces(self, run):
        run.side_effect = ["Hardware Port: Wi-Fi\nDevice: en1\nHardware Port: Bridge\nDevice: bridge0\n",
                           "en1 1500 <Link#1> A 12 0 12345 14 0 123 0\n"
                           "en1 1500 10.0.0.1 B 12 0 12345 14 0 123 0\n"
                           "utun1 1500 <Link#2> C 30 0 999 20 0 100 0\n"]
        self.assertEqual(m.interface_counters(m.physical_ports()), {"Wi-Fi en1": ("<Link#1>", (12345, 123))})


class StorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cfg = {"paths": {"state_dir": temp.name}}
        clock = patch("signalloft.usage.millis", return_value=MID+30000)
        clock.start()
        self.addCleanup(clock.stop)
        self.service = usage.Usage(cfg, StateStore(cfg))
        self.path = self.service.path
        self.service.settings = db.initialize(self.path)
        self.service.change("settings", ALL.copy())

    def fill(self, t=MID, site="example.com"):
        a = sample(0, data(10, 20, conn("id", 1, 2)))
        c = conn("id", 31, 52)
        c["metadata"]["processPath"] = "/example/user/App.app/Contents/foo"
        c["metadata"]["host"] = site
        b = sample(2000, data(110, 70, c), a)
        parts, _ = m.changes(a, b)
        self.service.batch.add(t, t+2000, parts, ALL, self.service.labels)

    def test_icons_read_history_without_changing_totals_and_drop_cleared_results(self):
        self.fill()
        svc = self.service
        svc.flush(MID+3000)
        before = svc.report("by=app", True)
        with patch.object(svc.icons, "lookup", return_value={"App": "png"}) as lookup:
            self.assertEqual(svc.app_icons("range=week")["icons"], {"App": "png"})
            lookup.assert_called_once_with(["App"])
            self.assertEqual(svc.report("by=app", True), before)

            def clear_during_lookup(_names):
                svc.change("clear", {"dimension": "app", "confirm": True})
                return {"App": "old"}

            lookup.side_effect = clear_during_lookup
            self.assertEqual(svc.app_icons("")["icons"], {})
            self.assertEqual(svc.report("by=app", True)["rows"], [])

    def test_sampling_shares_live_frame_and_batches_sensitive_data(self):
        svc = self.service
        t = 0
        def snapshot(*args, **kwargs):
            return data(10000 + t * 100, 800 + t, conn("c", 50 + t * 100, 40 + t)), "tcp"
        def counters(ports):
            return {"Wi-Fi en1": ("link", (50000 + t*1000, 6000 + t*100))}
        with (patch("signalloft.usage.millis", side_effect=lambda: MID+30000+t*1000),
              patch("signalloft.usage.time.monotonic", side_effect=lambda: 100+t),
              patch.object(m, "physical_ports", return_value={"en1": "Wi-Fi"}),
              patch.object(m, "interface_counters", side_effect=counters),
              patch.object(m, "load_index", return_value=INDEX),
              patch.object(m, "client_processes", return_value={"45100": "Browser"}) as helper,
              patch("signalloft.clash_api.request_with_session", side_effect=snapshot) as request):
            for t in range(0, 31, 2):
                svc.tick()
                self.assertEqual(svc.connections(), svc.connections())
            self.assertEqual(request.call_count, 16)
            helper.assert_called_once()
            r = svc.report("range=day", False)
            self.assertEqual(r["ranks"]["app"]["identified"], 3030)
            self.assertEqual(r["ranks"]["app"]["rows"][0]["name"], "Browser")
            self.assertEqual(r["ranks"]["site"]["rows"][0]["name"], "example.co.uk")
            self.assertEqual(r["meters"], [{"id": "s:a", "down": 3000, "up": 30}])
            self.assertEqual(svc.report("scope=nic", False)["meters"][0]["down"], 16000)
            # A clear during the controller request must invalidate the in-flight frame.
            def clear(*args, **kwargs):
                svc.change("clear", {"dimension": "app", "confirm": True})
                return snapshot()
            t += 2
            request.side_effect = clear
            svc.tick()
            self.assertIsNone(svc.previous)
            self.assertFalse(svc.report("by=app", True)["rows"])
            self.assertTrue(svc.report("by=site", True)["rows"])

    def test_index_bootstrap_and_changed_owner(self):
        svc = self.service
        proxy = {"name": "A1", "type": "ss", "server": "old.invalid"}
        svc.store.save_source_cache("a", {"nodes": [{"name": "A1", "proxy": proxy}]})
        doc = {"proxies": [proxy], "proxy-groups": [{"name": "AI"}]}
        with patch.object(m.network, "_profile", return_value=doc), patch.object(m, "load_sources", return_value=[{"id":"a"}]):
            self.assertEqual(m.load_index(svc.config, svc.store), ({"A1": "a"}, {"AI"}))
            proxy["server"] = "new.invalid"
            self.assertEqual(m.load_index(svc.config, svc.store)[0], {})
        index = {"owners": {"A1": "a"}, "hash": "old", "groups": ["AI"]}
        svc.store.replace({"profile_hash": "old", "usage_index": index})
        svc.store.mark_served("old")
        svc.store.update(lambda s: s.update(profile_hash="new", usage_index={
            "owners": {"A1": "b"}, "hash": "new", "groups": ["AI"]}))
        self.assertEqual(m.load_index(svc.config, svc.store)[0], {"A1": ""})

    def test_replay_privacy_and_retention(self):
        self.fill()
        self.fill(MID-40*db.DAY)
        self.fill(MID-91*db.DAY)
        batch = self.service.batch
        batch.commit(self.path, MID+3000, True)
        batch.commit(self.path, MID+3000)
        r = db.query(self.path, MID+5000, "week", "clash")
        self.assertEqual((len(r["points"]), r["points"][-1]["down"], r["points"][-1]["up"]), (7, 100, 50))
        self.assertEqual((r["ranks"]["app"]["identified"], r["ranks"]["site"]["identified"]), (80, 80))
        with closing(sqlite3.connect(self.path)) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM usage_hour").fetchone()[0], 2)
            self.assertEqual(con.execute("SELECT count(DISTINCT hour) FROM usage_dim WHERE dim='site'").fetchone()[0], 1)
            dump = ' '.join(con.iterdump())
            for s in ("private.", "45100", "127.0.0.1", "/example/"):
                self.assertNotIn(s, dump)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_flush_retry_after_lost_commit_acknowledgement(self):
        self.fill()
        batch = self.service.batch
        write = batch.commit

        def lose_ack(*args, **kwargs):
            write(*args, **kwargs)
            raise sqlite3.OperationalError("lost acknowledgement")

        with patch.object(batch, "commit", side_effect=lose_ack):
            with self.assertRaises(sqlite3.OperationalError):
                self.service.flush(MID+3000)
        self.assertTrue(self.service.write_error)
        self.assertIs(self.service.batch, batch)
        self.service.flush(MID+4000)
        self.assertFalse(self.service.write_error)
        report = db.query(self.path, MID+5000, "day", "clash")
        self.assertCountEqual(report["meters"], [
            {"id": "s:a", "down": 30, "up": 50},
            {"id": "unknown", "down": 70, "up": 0},
        ])
        self.assertEqual(report["ranks"]["app"]["identified"], 80)

    def test_clear_and_disabled_recording(self):
        self.fill()
        self.service.change("clear", {"dimension": "site", "confirm": True})
        self.service.flush(MID+10000)
        r = db.query(self.path, MID+15000, "month", "clash")
        self.assertEqual(r["ranks"]["site"]["rows"], [])
        self.assertGreater(len(r["ranks"]["app"]["rows"]), 0)
        self.service.change("settings", {**ALL, "enabled": False})
        self.assertFalse(db.initialize(self.path)["enabled"])
        with patch("signalloft.clash_api.request_with_session") as request:
            self.service.tick()
            request.assert_not_called()
        self.service.change("clear", {"dimension": "all", "confirm": True})
        self.assertFalse(db.query(self.path, MID+15000, "month", "clash")["meters"])

    def test_label_cap_survives_restart(self):
        from collections import Counter
        def add(i):
            parts = Counter({("direct", "", "", f"n{i}.com", f"App-{i}"): 1})
            self.service.batch.add(MID+i, MID+i+1, [parts, Counter()], ALL, self.service.labels)
        for i in range(512):
            add(i)
        self.service.flush(MID+600)
        self.service.labels = db.current_labels(self.path, MID+700)
        add(512)
        self.service.flush(MID+800)
        for dim, limit in (("site", 512), ("app", 192)):
            result = db.query(self.path, MID+900, "day", "clash", by=dim)
            self.assertEqual(result["count"], limit+1)
            self.assertEqual(result["down"], 513)
            self.assertIn(m.OTHER, [r["name"] for r in result["rows"]])

    def test_boundaries_filter_and_paging(self):
        self.assertEqual(db.boundaries("month", MID+1), (MID, db.DAY, 1))
        self.assertEqual(db.boundaries("day", MID-1), (MID-db.DAY, m.HOUR, 24))
        self.fill()
        self.service.flush(MID+10000)
        out = db.query(self.path, MID+10000, "day", "clash", by="app", route="s:a", limit=1)
        self.assertEqual((out["rows"][0]["name"], out["down"]), ("App", 30))
        self.assertEqual(db.query(self.path, MID+10000, "day", "clash", by="app", offset=2)["rows"], [])
        self.assertFalse(db.query(self.path, MID+10000, "day", "nic")["meters"])
