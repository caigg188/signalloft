import datetime as dt
import json
import tempfile
import unittest
from contextlib import closing, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from signalloft import ip_exits, ip_history, ip_limits, ip_quality, ip_refresh, ip_sources, network, util
from signalloft.state import StateStore


class ExitRefreshTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cfg = {"paths": {"state_dir": str(self.root)}, "server": {"sub_token": "test-token"},
                    "clash": {"mixed_port": 19191}}
        self.store = StateStore(self.cfg)
        self.quality = ip_quality.ManualLookup(self.cfg, self.store)
        self.quality.key_store.initialize()
        self.history = self.quality.history
        self.manager = Mock(running=False)
        self.refresh = ip_refresh.Refresh(self.quality, self.manager)
        self.now = 1800000000
        self.events = []
        self.ip = "1.1.1.1"
        self.raw = {"name": "first", "server": "private.invalid", "port": 443,
                    "type": "ss", "password": "never-on-disk-in-history"}
        self.publish([self.raw])
        self.mock("signalloft.ip_refresh.time.time", side_effect=lambda: self.now)
        self.mock("signalloft.util.now", side_effect=lambda: dt.datetime.fromtimestamp(self.now, util.TZ))
        self.mock("signalloft.ip_probe.resolve", return_value=self.raw)
        self.session = self.mock("signalloft.ip_probe._isolated", side_effect=lambda *a: nullcontext((9001, "auth")))
        self.mock("signalloft.ip_sources.request", side_effect=self.request)
        self.lookup = self.mock("signalloft.ip_sources.lookup", side_effect=self.provider)
        self.mock("signalloft.ip_services.inspect", side_effect=AssertionError("unexpected service test"))
        self.fake_wait()

    def mock(self, name, **kwargs):
        p = patch(name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def fake_wait(self):
        def wait(seconds):
            self.now += seconds
            return False
        self.refresh.stop.wait = wait

    def publish(self, nodes, instance=""):
        self.doc = {"proxies": nodes, "proxy-groups": [{"name": "SignalLoft-" + "a" * 32}]}
        payload = json.dumps(self.doc)
        digest = util.sha256_text(payload)
        (self.root / "current.yaml").write_text(payload)
        self.store.replace({"profile_hash": digest, "ip_instances": {"demo": instance},
                            "sources": {"demo": {"stale": False}}, "usage_index": {
                                "hash": digest, "owners": {r["name"]: "demo" for r in nodes}}})
        self.refs = [k for k, _ in network.published_nodes(self.doc)]

    def request(self, host, path, **kw):
        self.assertEqual((kw["port"], kw["auth"]), (9001, "auth"))
        self.events.append((host, self.now))
        if host == "api.ipify.org":
            return self.ip
        if path == "/ip":
            return self.ip
        self.assertEqual((host, path), ("api-ipv4.ip.sb", "/geoip"))
        return {"ip": self.ip, "asn": 13335, "asn_organization": "example", "country_code": "JP"}

    def provider(self, name, target, key, port):
        self.assertEqual((target, port), (self.ip, 19191))
        self.events.append((name, self.now))
        return {"state": "ok", **{
            "ripe": {"asns": [13335]}, "rir": {"registered_code": "US"},
            "ip2location": {"geo": {"code": "JP"}},
            "layer3": {"classification": "Business", "geo": {"code": "JP"}, "signals": {"proxy": True},
                           "score": 99, "hostname": "not-a-summary"},
        }[name]}

    def enable(self, batch=5):
        before = self.refresh.options()
        return self.refresh.options({"settings": {"auto": True, "batch": batch}, "expected": before})

    def run_job(self):
        # Run the actual worker in the test thread so exceptions fail the test.
        with patch("signalloft.ip_refresh.threading.Thread",
                   side_effect=lambda target, args, **kw: Mock(start=lambda: target(*args), is_alive=lambda: False)):
            self.refresh.tick()

    def measure(self):
        r = {"ip": self.ip, "checked_at": util.iso(), "asns": [13335], "providers": [
            {"id": "proxycheck", "state": "ok", "usage": "Residential", "asn": 13335}],
            "observation": {"observed_at": util.iso(), "node_ref": self.refs[0], "binding": "stable",
                            "checks": [{"id": "claude", "state": "normal"}]}}
        return self.history.save(r, self.raw)

    def disable(self):
        return self.refresh.options({"expected": self.refresh.options(), "settings": {"auto": False, "batch": 5}})

    def test_disabled_preference_survives_restart(self):
        self.assertEqual(self.refresh.options(), {"auto": True, "batch": 5})
        self.disable()
        self.refresh = ip_refresh.Refresh(ip_quality.ManualLookup(self.cfg, self.store), self.manager)
        self.assertEqual(self.refresh.options(), {"auto": False, "batch": 5})
        self.run_job()
        self.session.assert_not_called()

    def test_default_serial_request_gap_shared_ips_and_no_full_report(self):
        self.publish([self.raw, {**self.raw, "name": "second", "port": 789}])
        start = self.now
        self.run_job()
        self.run_job()
        self.assertEqual([t - start for _, t in self.events], [0, 5, 10, 15, 20])
        self.now = start + 30
        self.run_job()
        self.assertEqual([t - start for _, t in self.events], [0, 5, 10, 15, 20, 30, 35])
        self.assertEqual(self.lookup.call_count, 3)
        result = self.history.page()
        self.assertEqual(result["entries"], [])
        summary = result["summary"]
        self.assertEqual(len(summary["exits"]), 2)
        self.assertEqual(set(summary["networks"]), {self.ip})
        self.assertIn("Business", str(summary))
        for value in ("private.invalid", "never-on-disk-in-history", "not-a-summary", "score", "'proxy'"):
            self.assertNotIn(value, str(summary))
        self.assertNotIn(b"private.invalid", self.history.path.read_bytes())

    def test_report_retention_and_manual_queue_when_auto_off(self):
        self.disable()
        first = self.measure()
        self.assertEqual(first["expires"], self.now + 15 * 86400)
        self.now += 8 * 86400
        self.assertEqual(self.refresh.options({"queue": self.refs}), {"queued": 1})
        self.run_job()
        self.assertEqual(self.history.page()["entries"][0]["expires"], first["expires"])
        self.assertEqual(self.lookup.call_count, 3)
        self.now = first["expires"]
        self.history.prune()
        result = ip_history.History(self.cfg, self.store).page()
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["summary"]["exits"][self.refs[0]]["ip"], self.ip)
        self.assertIn("Residential", str(result["summary"]))

    def test_rename_reorder_removal_and_reimport(self):
        self.measure()
        self.publish([{**self.raw, "name": "renamed"}])
        self.assertEqual(self.history.page()["entries"][0]["nodes"][0]["observation"]["node_ref"], self.refs[0])
        self.publish([self.raw], "new-subscription")
        page = self.history.page()
        self.assertFalse(page["summary"]["exits"][self.refs[0]]["ip"])
        self.assertEqual(page["summary"]["networks"], {})
        self.assertIsNone(page["entries"][0]["report"]["observation"]["node_ref"])
        self.assertEqual(page["entries"][0]["nodes"], [])

    def test_old_inflight_request_cannot_restore_deleted_subscription_or_supersede_manual(self):
        self.enable()
        with patch("signalloft.ip_sources.exit_info", side_effect=lambda *a:
                   (self.publish([self.raw], "new") or self.ip, {})):
            self.run_job()
        self.assertFalse(self.history.page()["summary"]["exits"][self.refs[0]]["ip"])
        self.now += 31
        with patch("signalloft.ip_sources.exit_info", side_effect=lambda *a:
                   (self.measure() and "8.8.8.8", {})):
            self.run_job()
        self.assertEqual(self.history.page()["summary"]["exits"][self.refs[0]]["ip"], self.ip)
        self.lookup.assert_not_called()

    def test_outage_conflict_and_returning_to_original_ip_do_not_revive_services(self):
        self.measure()
        self.enable()
        self.now += 3 * 86400
        with patch("signalloft.ip_sources.request", side_effect=TimeoutError):
            self.run_job()
        old = self.history.page()["summary"]["exits"][self.refs[0]]
        self.assertEqual((old["status"], old["ip"]), ("failed", self.ip))
        self.now += 301
        with patch("signalloft.ip_probe._echo", return_value={"ip": "9.9.9.9"}):
            self.run_job()
        other = self.history.page()["summary"]["exits"][self.refs[0]]
        self.assertEqual((other["status"], other["observed"]), ("multiple", old["observed"]))
        for self.ip in ("8.8.8.8", "1.1.1.1"):
            self.now += 3 * 86400
            self.run_job()
            page = self.history.page()
            self.assertEqual(page["summary"]["exits"][self.refs[0]]["ip"], self.ip)
            self.assertEqual(page["entries"][0]["nodes"], [])

    def test_initial_migration_retains_named_measurement_after_expiry(self):
        self.history.store = None
        self.measure()
        # v0.21 had the two history tables, without any independent summaries.
        with closing(self.history._connect()) as db, db:
            db.execute("DROP TABLE ip_exits")
            db.execute("DROP TABLE ip_networks")
        self.history = ip_history.History(self.cfg, self.store)
        self.assertEqual(self.history.page()["entries"][0]["nodes"][0]["observation"]["node_ref"], self.refs[0])
        self.now += 16 * 86400
        self.history.prune()
        self.assertIn("Residential", str(self.history.page()["summary"]))

    def test_limits_shared_across_restart_and_stale_refresh_skips_requests(self):
        self.enable()
        self.store.update(lambda st: st["sources"]["demo"].update(stale=True))
        self.run_job()
        self.session.assert_not_called()
        for i in range(25):
            self.assertEqual(ip_refresh.reserve(self.history, "proxycheck", "", False), 0)
        for i in range(75):
            self.assertEqual(ip_refresh.reserve(self.history, "proxycheck", "", True), 0)
        restarted = ip_history.History(self.cfg, self.store)
        self.assertGreater(ip_refresh.reserve(restarted, "proxycheck", "", True), 0)
        ip_limits.cooldown(self.history, "ripe", 321)
        self.assertEqual(ip_refresh.reserve(restarted, "ripe", "", False), 321)
        self.now += 86400
        self.assertEqual(ip_refresh.reserve(restarted, "proxycheck", "", True), 0)

    def test_invalid_source_ip_and_partial_fields(self):
        with patch("signalloft.ip_sources.request", return_value={"ip": "127.0.0.1"}):
            with self.assertRaises(ValueError):
                ip_sources.exit_info(123, "auth")
        self.measure()
        with closing(self.history._connect()) as db, db:
            ip_exits.update_network(db, self.ip, [{"id": "proxycheck", "state": "ok", "org": "new"}], self.now)
            self.assertIn("Residential", str(ip_exits.read_network(db, self.ip)))
            ip_exits.update_network(db, self.ip, [{"id": "ripe", "state": "ok", "asns": [42]}], self.now)
            self.assertNotIn("Residential", str(ip_exits.read_network(db, self.ip)))

    def test_default_cycle_persists_for_48_hours_across_restart(self):
        start = self.now
        self.run_job()
        self.assertEqual(self.session.call_count, 1)
        self.refresh = ip_refresh.Refresh(ip_quality.ManualLookup(self.cfg, self.store), self.manager)
        self.fake_wait()
        self.now = start + 48 * 3600 - 1
        self.run_job()
        self.assertEqual(self.session.call_count, 1)
        self.now += 1
        self.run_job()
        self.assertEqual(self.session.call_count, 2)
        self.assertEqual(self.history.page()["entries"], [])

    def test_background_never_uses_unverified_proxycheck_key(self):
        store = self.quality.key_store
        _, info = store.snapshot()
        secret = "dummy-test-value"
        name = "proxycheck"
        store.update({"source": name, "revision": info[name]["revision"], "key": secret})
        store.record({name: {"state": "limited", "retry_after": 3600, "checked_at": util.iso()}},
                     store.snapshot()[0])
        self.run_job()
        self.assertEqual([c.args[0] for c in self.lookup.call_args_list], ["ripe", "rir", "layer3"])
        self.now += 3600
        self.run_job()
        self.assertFalse(any(c.args[2] for c in self.lookup.call_args_list))
        store.record({name: {"state": "ok", "checked_at": util.iso()}}, store.snapshot()[0])
        self.assertNotIn("verified_at", self.quality.key_status()[name])
        self.assertEqual(self.quality.key_status()[name]["last"], "unconfirmed")
        self.assertNotIn(secret, str(self.history.page()))

    def test_slots_and_optimistic_settings(self):
        keys = [str(i) for i in range(141)]
        times = sorted(ip_refresh.next_slot(keys, key, self.now) for key in keys)
        self.assertEqual(set(b - a for a, b in zip(times, times[1:])), {1225, 1226})
        for key in keys:
            due = ip_refresh.next_slot(keys, key, self.now)
            self.assertEqual(ip_refresh.next_slot(keys, key, due), due + 48 * 3600)
        old = self.refresh.options()
        self.enable(10)
        self.assertIsNone(self.refresh.options({"expected": old, "settings": old}))
        for broken in ({"queue": ["unknown"]}, {"queue": "x"}, {"settings": {**old, "batch": 6}, "expected": old}):
            with self.assertRaises(ValueError):
                self.refresh.options(broken)

    def test_cancel_during_echo_and_disabled_restart_do_not_send_more_requests(self):
        self.disable()
        self.refresh.options({"queue": []})

        def cancel(*args):
            self.assertEqual(self.refresh.options({"cancel": True}), {"cancelled": 1})
            return self.ip, {"id": "ipsb", "state": "ok"}

        with patch("signalloft.ip_sources.exit_info", side_effect=cancel):
            self.run_job()
        self.assertEqual(self.events, [])
        self.now += 60
        self.run_job()
        self.assertEqual(self.session.call_count, 1)
        profile = self.history.page(basic=True)["summary"]["exits"][self.refs[0]]
        self.assertFalse(profile["queued"])
        self.assertEqual(profile["ip"], "")

    def test_provider_cooldown_defers_type_but_keeps_verified_address_and_route(self):
        self.enable()
        ip_limits.cooldown(self.history, "layer3", 3600)
        ip_limits.cooldown(self.history, "ipfast", 3600)
        self.run_job()
        summary = self.history.page(basic=True)["summary"]
        self.assertEqual(summary["networks"][self.ip]["asns"], [13335])
        self.assertNotIn("Business", str(summary))
        self.now += 3601
        self.run_job()
        self.assertEqual(self.session.call_count, 1)
        self.assertIn("Business", str(self.history.page(basic=True)["summary"]))

    def test_manual_confirmed_exit_survives_full_outage_and_no_history_record(self):
        ref = self.refs[0]
        observation = {"node_ref": ref, "echoes": [{"ip": self.ip}], "binding": "stable",
                       "observed_at": util.iso()}
        with patch("signalloft.ip_probe.observe", return_value=observation), \
                patch("signalloft.ip_sources.lookup", return_value={"state": "offline"}):
            handle = self.quality.observe({"kind": "node", "ref": ref})["id"]
            self.quality.query(self.ip, observation=handle)
        page = self.history.page()
        self.assertEqual(page["entries"], [])
        self.assertEqual(page["summary"]["exits"][ref]["ip"], self.ip)

    def test_fast_resume_reuses_one_network_and_leaves_regular_settings_untouched(self):
        self.publish([dict(self.raw, name=str(i), port=443 + i) for i in range(8)])
        self.disable()
        # Simulate interruption between the durable enqueue and the first worker.
        with patch.object(self.refresh, "tick"):
            self.assertEqual(self.refresh.options({"fast": []}), {"queued": 8})
            self.assertIsNone(self.refresh.options({"fast": []}))
        self.refresh = ip_refresh.Refresh(ip_quality.ManualLookup(self.cfg, self.store), self.manager)
        self.fake_wait()
        self.refresh.tick()
        self.refresh.worker.join(5)
        self.assertFalse(self.refresh.worker.is_alive())
        rows = self.history.page()["summary"]["exits"]
        self.assertEqual(len(rows), 8)
        self.assertEqual({(r["ip"], r["queued"]) for r in rows.values()}, {(self.ip, 0)})
        self.assertEqual(self.session.call_count, 8)
        self.assertEqual(self.lookup.call_count, 3)
        self.assertFalse(self.refresh.options()["auto"])
        with closing(self.history._connect()) as db:
            self.assertEqual(db.execute("SELECT count(DISTINCT batch) FROM ip_attempts").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM ip_field_retry").fetchone()[0], 0)

    def test_fast_restart_after_binding_does_not_repeat_exit(self):
        with patch.object(self.refresh, "_enrich", side_effect=ip_refresh.Cancelled):
            self.refresh.options({"fast": self.refs})
            self.refresh.worker.join(3)
        self.assertEqual(self.history.page()["summary"]["exits"][self.refs[0]]["queued"], 2)
        self.refresh = ip_refresh.Refresh(self.quality, self.manager)
        self.fake_wait()
        self.refresh.tick()
        self.refresh.worker.join(3)
        self.assertIn("Business", str(self.history.page()["summary"]))
        self.assertEqual(self.session.call_count, 1)
        self.assertEqual(self.lookup.call_count, 3)

    def test_mixed_family_falls_back_to_two_ipv4_echoes_before_targeted_geo(self):
        def source(name, target, key, port):
            if name == "ipsb":
                return {"state": "ok", "asn": 13335, "org": "example", "geo": {"code": "JP"}}
            return self.provider(name, target, key, port)

        self.lookup.side_effect = source
        with patch("signalloft.ip_sources.exit_info", side_effect=ip_sources.Unavailable("invalid", 0, 200, "address_family")):
            self.run_job()
        self.assertEqual([x[0] for x in self.events[:2]], ["api-ipv4.ip.sb", "api.ipify.org"])
        self.assertIn("ipsb", [c.args[0] for c in self.lookup.call_args_list])
        self.assertEqual(self.history.page()["summary"]["exits"][self.refs[0]]["ip"], self.ip)
        with closing(self.history._connect()) as db:
            self.assertEqual(db.execute("SELECT reason FROM ip_attempts WHERE provider='ipsb_exit'").fetchone()[0],
                             "address_family")

    def test_unknown_type_then_location_tiebreaker_and_missing_rir_only(self):
        def provider(name, *args, **kwargs):
            if name == "layer3":
                return {"state": "ok", "classification": "isp", "as_type": "residential",
                        "geo": {"code": "US"}}
            if name == "ipfast":
                return {"state": "ok", "usage": "mobile"}
            if name == "rir":
                return {"state": "empty"}
            return self.provider(name, *args, **kwargs)

        self.lookup.side_effect = provider
        self.run_job()
        self.assertEqual([c.args[0] for c in self.lookup.call_args_list],
                         ["ripe", "rir", "layer3", "ipfast", "ip2location"])
        result = self.history.page()["summary"]
        self.assertIn("mobile", str(result))
        self.assertNotIn("residential", str(result))
        with closing(self.history._connect()) as db:
            retries = ip_exits.retries(db, self.ip)
            self.assertEqual(set(retries), {"registered"})
            self.assertIn(retries["registered"]["due"] - self.now, range(300, 331))
        self.now += 331
        self.lookup.side_effect = self.provider
        self.run_job()
        self.assertEqual(self.lookup.call_count, 6)
        self.assertEqual(self.lookup.call_args.args[0], "rir")
        self.assertEqual(self.session.call_count, 1)
        self.assertEqual(self.history.page()["summary"]["exits"], result["exits"])

    def test_deleted_subscription_during_enrichment_drops_late_response(self):
        def late(*args, **kwargs):
            self.publish([self.raw], "other")
            self.history.sync()
            return {"state": "ok", "asns": [135]}
        self.lookup.side_effect = late
        self.run_job()
        result = self.history.page()["summary"]
        self.assertEqual(result["networks"], {})
        self.assertFalse(result["exits"][self.refs[0]]["ip"])
        with closing(self.history._connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM ip_field_retry").fetchone()[0], 0)

    def test_breaker_survives_restart_and_has_one_recovery_trial(self):
        self.history.sync()
        for _ in range(3):
            self.assertEqual(ip_refresh.reserve(self.history, "layer3", "", True), 0)
            ip_limits.record(self.history, "layer3", {"state": "timeout"}, "auto", 0)
            self.now += 2
        history = ip_history.History(self.cfg, self.store)
        self.assertEqual(ip_refresh.reserve(history, "layer3", "", True), 598)
        self.now += 598
        self.assertEqual(ip_refresh.reserve(history, "layer3", "", True), 0)
        self.now += 4
        self.assertGreater(ip_refresh.reserve(history, "layer3", "", True), 0)
        ip_limits.record(history, "layer3", {"state": "ok"}, "auto", 0)
        self.assertEqual(ip_refresh.reserve(history, "layer3", "", True), 0)

    def test_no_increased_budget_on_configured_key_and_no_automatic_anonymous_retry(self):
        self.history.sync()
        for _ in range(100):
            self.assertEqual(ip_refresh.reserve(self.history, "proxycheck", "configured", False), 0)
        self.assertGreater(ip_refresh.reserve(self.history, "proxycheck", "configured", False), 0)
        self.now += 86400
        row = {"state": "denied", "http_status": 401, "reason": "auth_invalid"}
        ip_limits.record(self.history, "proxycheck", row, "manual", 0)
        self.assertEqual(ip_refresh.reserve(self.history, "proxycheck", "", False), -1)
        self.assertEqual(ip_refresh.reserve(self.history, "proxycheck", "configured", False, confirm=True), 0)
        ip_limits.record(self.history, "proxycheck", {"state": "ok"}, "manual", 0, confirm=True)
        self.assertEqual(ip_refresh.reserve(self.history, "proxycheck", "", False), 0)

    def test_rate_limit_hands_off_immediately_and_stops_other_nodes_calling_primary(self):
        def source(name, *args, **kw):
            if name == "layer3":
                return {"state": "limited", "http_status": 429, "reason": "rate_limit", "retry_after": 900}
            if name == "ipfast":
                return {"state": "ok", "usage": "residential", "geo": {"code": "JP"}}
            return self.provider(name, *args, **kw)

        self.lookup.side_effect = source
        self.run_job()
        self.assertIn("residential", str(self.history.page()["summary"]))
        self.assertEqual([c.args[0] for c in self.lookup.call_args_list], ["ripe", "rir", "layer3", "ipfast"])
        self.assertGreater(ip_refresh.reserve(self.history, "layer3", False, False), 0)
        with closing(self.history._connect()) as db:
            self.assertEqual(ip_exits.retries(db, self.ip), {})

    def test_fast_cancel_during_echo_does_not_commit_or_fetch_metadata(self):
        def cancel(*a):
            self.refresh.options({"cancel": True})
            return self.ip, {"id": "ipsb", "state": "ok"}
        with patch("signalloft.ip_sources.exit_info", side_effect=cancel):
            self.refresh.options({"fast": []})
            self.refresh.worker.join(3)
        row = self.history.page()["summary"]["exits"][self.refs[0]]
        self.assertEqual((row["queued"], row["ip"]), (0, ""))
        self.lookup.assert_not_called()
