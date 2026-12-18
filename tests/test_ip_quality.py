import contextlib
import io
import ipaddress
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from signalloft import ip_probe, ip_quality, ip_sources, network

IP = "1.1.1.1"
ASN = 13335


class SourcesTest(unittest.TestCase):
    @patch("signalloft.ip_sources.http.client.HTTPSConnection")
    def test_proxycheck_refusals_distinguish_account_quota_policy_and_auth(self, conn):
        tunnel = conn.return_value
        res = tunnel.getresponse.return_value.__enter__.return_value
        for status, message, header, reason, retry in [
            (403, "100 queries exhausted, sign up for a free API key", "", "anonymous_quota", 86400),
            (403, "1,000 free queries exhausted", "900", "daily_quota", 900),
            (200, "daily quota exceeded", "", "daily_quota", 86400),
            (401, "Access denied", "", "auth_invalid", 0),
            (403, "invalid API key", "", "auth_invalid", 0),
            (403, "Access denied", "", "restricted", 0),
            (429, "Rate limit exceeded", "82", "rate_limit", 82),
        ]:
            res.status = status
            res.getheader.return_value = header
            res.read.return_value = json.dumps({"status": "denied", "message": message + " SECRET"}).encode()
            result = ip_sources.lookup("proxycheck", IP, "SECRET")
            self.assertEqual((result["http_status"], result["reason"], result["retry_after"]),
                             (status, reason, retry))
            self.assertNotIn("SECRET", str(result))
            self.assertNotIn("SECRET", tunnel.request.call_args.args[1])
        res.status = 403
        res.read.return_value = b"x" * 4097
        self.assertEqual(ip_sources.lookup("proxycheck", IP, "SECRET")["reason"], "restricted")
        res.read.assert_called_with(4097)

    def test_address_classification_is_independent_of_asn_industry(self):
        row, _ = self.lookup("ipfast", {"ok": True, "data": {
            "ip": IP, "net": {"type": "business", "asn": ASN}}})
        self.assertEqual(row["usage"], "")
        row, _ = self.lookup("layer3", {"ip": IP, "type": "residential"})
        self.assertEqual(row["classification"], "residential")

    def test_public_literal_only(self):
        self.assertEqual(ip_sources.public_ip(" 2606:4700:4700:0::1111 "), "2606:4700:4700::1111")
        for value in [None, 123, [], {}, "example.org", "https://1.1.1.1", "1.1.1.1/24",
                      "1.1.1.1:80", "127.0.0.1", "0.0.0.0", "10.0.0.1", "169.254.0.1",
                      "100.64.0.1", "203.0.113.12", "198.18.0.1", "224.1.1.1",
                      "::1", "fc00::", "ff02::1", "2001:db8::1", "::ffff:1.1.1.1",
                      "2606:4700:4700::1111%en0", "1.1.1.1\r\nx: test"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                ip_sources.public_ip(value)

    def lookup(self, source, response, target=IP, key=""):
        with patch.object(ip_sources, "request", return_value=response) as get:
            row = ip_sources.lookup(source, target, key)
            self.assertNotIn("SECRET", json.dumps(row))
            return row, get.call_args

    @patch.object(ip_sources, "request", side_effect=ip_sources.ssl.SSLError("SECRET"))
    def test_ssl_failure_is_not_a_missing_risk_flag(self, request):
        self.assertEqual(ip_sources.lookup("ipapi", IP, ""), {"state": "tls"})
        request.assert_called_once()

    def test_iplocate_privacy_without_contact_or_unknown_fields(self):
        data = {"ip": IP, "country_code": "JP", "city": "Tokyo", "asn": {"asn": "AS13335"},
                "privacy": {"is_proxy": False, "is_tor": 1, "is_abuser": True}, "abuse": {"name": "SECRET"}}
        row, _ = self.lookup("iplocate", data)
        self.assertEqual((row["asn"], row["geo"]["code"]), (ASN, "JP"))
        self.assertEqual(row["signals"], {"proxy": False, "abuser": True})
        self.assertNotEqual(self.lookup("iplocate", {**data, "ip": "9.9.9.9"})[0]["state"], "ok")

    def test_abuse_window_missing_key_zero_and_bad_reports(self):
        empty, call = self.lookup("abuse", {})
        self.assertEqual(empty["state"], "unconfigured")
        self.assertIsNone(call)
        data = {"ipAddress": IP, "totalReports": 0, "numDistinctUsers": 0,
                "abuseConfidenceScore": 0, "lastReportedAt": None}
        row, call = self.lookup("abuse", {"data": data}, key="SECRET")
        self.assertEqual(row["signals"], {"abuser": False})
        self.assertIn("maxAgeInDays=30", call.args[1])
        self.assertNotIn("SECRET", call.args[1])
        self.assertEqual(call.kwargs["key"], "SECRET")
        for invalid in ({"ipAddress": "9.9.9.9"}, {"totalReports": True}, {"numDistinctUsers": 3},
                        {"abuseConfidenceScore": 101}, {"lastReportedAt": "2099-01-01T01:01:01Z"}):
            row, _ = self.lookup("abuse", {"data": {**data, **invalid}}, key="SECRET")
            self.assertNotEqual(row["state"], "ok")

    def test_ip_address_flags_and_zero(self):
        data = dict(ip=IP, risk={"is_proxy": False, "is_tor": "false", "is_vpn": 0, "risk_score": 0},
                    isp={"asn": "AS13335", "org": "Example"}, token="SECRET")
        ipq, _ = self.lookup("ipquery", data)
        self.assertEqual(ipq["signals"], {"proxy": False})
        self.assertEqual((ipq["score"], ipq["asn"]), (0, ASN))
        pub, _ = self.lookup("ip2location", {"ip": IP, "is_proxy": True, "asn": "13335"})
        self.assertEqual(pub["signals"], {"public_proxy": True})
        pc, _ = self.lookup("proxycheck", {"status": "ok", IP: {
            "network": {"asn": "AS13335", "type": "Residential"},
            "detections": {"proxy": True, "vpn": False, "confidence": 100, "risk": 0}}})
        self.assertEqual((pc["usage"], pc["asn"], pc["score"]), ("Residential", ASN, 0))
        self.assertEqual(pc["signals"], {"vpn": False, "proxy": True})

    def test_free_sources_keep_proxy_scopes_and_usage_separate(self):
        sample = {"ok": True, "data": {"ip": IP, "net": {"asn": "AS13335"}, "usage": {"key": "residential"},
                                        "geo": {"country_code": "AU", "city": "Sydney"}, "risk": 0,
                                        "flags": {"proxy": True, "vpn": False, "tor": 0, "abuse": True},
                                        "extra": {"blocklist": False, "token": "SECRET"}}}
        row, call = self.lookup("ipfast", sample, key="SECRET")
        self.assertEqual(call.args, ("ipfastcheck.com", "/short/" + IP))
        self.assertEqual(call.kwargs, {"port": 7897})
        self.assertEqual((row["usage"], row["score"], row["asn"]), ("residential", 0, ASN))
        self.assertEqual(row["signals"], {"public_proxy": True, "vpn": False, "abuser": True, "blocklist": False})
        sample["data"]["ip"] = "8.8.8.8"
        self.assertEqual(self.lookup("ipfast", sample)[0]["state"], "invalid")
        intel = {"ip": IP, "type": "isp", "network": {"type": "isp", "asn": ASN, "abuse_email": "SECRET"},
                 "flags": {"proxy": True, "relay": False, "hosting": False, "tor": "false"},
                 "risk": {"score": 40}, "location": {"country": "US", "city": "Los Angeles"}}
        row, call = self.lookup("layer3", intel, key="SECRET")
        self.assertEqual(call.args, ("api.layer3intel.com", "/open/" + IP))
        self.assertEqual(call.kwargs, {"port": 7897})
        self.assertEqual((row["geo"]["code"], row["score"]), ("US", 40))
        self.assertNotIn("usage", row)
        self.assertEqual(row["classification"], "isp")
        intel["type"] = "residential"
        self.assertEqual(self.lookup("layer3", intel)[0]["classification"], "residential")
        self.assertEqual(row["signals"], {"proxy": True, "relay": False, "hosting": False})
        self.assertEqual(self.lookup("layer3", intel, "8.8.8.8")[0]["state"], "invalid")
        row, call = self.lookup("layer3", intel, "2606:4700:4700::1111")
        self.assertEqual((row["state"], call), ("unsupported", None))

    def test_rir_is_an_independent_most_specific_registration(self):
        def prefix(ip, bits):
            return str(ipaddress.ip_network((ip, bits), strict=False))

        record = {"rir": "APNIC", "resource": prefix(IP, 24), "status": "ASSIGNED",
                  "country": "AU", "registration": "2011-08-11T00:00:00", "extra": "SECRET"}
        rows = [dict(record, resource=prefix(IP, 8), country="US"), record]
        sample = {"status": "ok", "data": {"resource": IP + "/32", "rirs": rows}}
        row, call = self.lookup("rir", sample)
        self.assertEqual(call.args, ("stat.ripe.net", "/data/rir/data.json?resource=1.1.1.1&lod=2"))
        self.assertEqual(row, {"state": "ok", "prefix": prefix(IP, 24), "registry": "APNIC",
                               "registered": "2011-08-11", "registered_code": "AU"})
        self.assertEqual(self.lookup("rir", sample, "8.8.8.8")[0]["state"], "invalid")
        rows.append(dict(record, country="JP"))
        self.assertEqual(self.lookup("rir", sample)[0]["state"], "ambiguous")
        rows[:] = [dict(record, country="ZZ"), dict(record, status="RESERVED"),
                   dict(record, resource=prefix("8.8.8.8", 24))]
        self.assertEqual(self.lookup("rir", sample)[0]["state"], "empty")
        ipv6 = "2606:4700:4700::1111"
        sample["data"]["resource"] = ipv6 + "/128"
        rows[:] = [dict(record, country="US", resource=prefix(ipv6, 32), status="ALLOCATED")]
        self.assertEqual(self.lookup("rir", sample, ipv6)[0]["registered_code"], "US")

    def test_ipapi_anonymous_and_keyed_shapes(self):
        anon, _ = self.lookup("ipapi", dict(ip=IP, asn="AS13335 Example", city="Tokyo", lat=0, lon=0))
        self.assertEqual((anon["asn"], anon["org"], anon["geo"]["lon"]), (ASN, "Example", 0))
        self.assertEqual(anon["signals"], {})
        keyed, call = self.lookup("ipapi", {"ip": IP, "asn": {"asn": ASN, "org": "Example", "type": "isp"},
                                          "location": {"country_code": "US"}, "is_tor": False,
                                          "company": {"abuser_score": "SECRET"}}, key="SECRET")
        self.assertNotIn("SECRET", call.args[1])
        self.assertEqual(keyed["signals"], {"tor": False})
        self.assertFalse(keyed["basic"])
        self.assertNotIn("score", keyed)
        for fields in ({"asn": "AS13335 Example"}, {"asn": {"asn": "bad"}},
                       {"asn": {"asn": ASN}, "docs": "https://ipapi.is/free-tier.html"}):
            basic, _ = self.lookup("ipapi", {"ip": IP, "city": "Tokyo", **fields}, key="SECRET")
            self.assertTrue(basic["basic"])
        flags_only, _ = self.lookup("ipapi", {"ip": IP, "asn": None, "is_vpn": False}, key="SECRET")
        self.assertFalse(flags_only["basic"])
        warning, _ = self.lookup("proxycheck", {"status": "warning", IP: {"network": {"asn": ASN}}}, key="SECRET")
        self.assertTrue(warning["key_unconfirmed"])

    def test_reject_wrong_address_and_prefix(self):
        for name in ("ipapi", "ip2location", "ipquery", "proxycheck"):
            data = {"ip": "8.8.8.8", "status": "ok", "8.8.8.8": {"network": {"type": "Hosting"}}}
            self.assertEqual(self.lookup(name, data)[0]["state"], "invalid")
        data = {"status": "ok", "data": {"asns": ["13335", 15169], "prefix": "8.8.8.0/24"}}
        self.assertEqual(self.lookup("ripe", data)[0]["state"], "invalid")
        data["data"]["prefix"] = "1.1.1.0/24"
        self.assertEqual(self.lookup("ripe", data)[0]["asns"], [13335, 15169])
        data["data"]["asns"] = ["bad"]
        self.assertEqual(self.lookup("ripe", data)[0]["state"], "invalid")

    def test_radar_percentage_no_invented_complement(self):
        meta = {"normalization": "PERCENTAGE", "confidenceInfo": {"level": None}}
        data = {"success": True, "result": {"summary_0": {"bot": "0", "human": "100.0"}, "meta": meta}}
        row, call = self.lookup("radar", data, ASN, "SECRET")
        self.assertEqual(row["bot"], 0)
        self.assertIn("bot_class?asn=13335&dateRange=7d", call.args[1])
        self.assertNotIn("SECRET", call.args[1])
        self.assertNotIn(IP, call.args[1])
        for stats, status in [({}, "empty"), ({"bot": 12}, "invalid"), ({"human": 20, "bot": 20}, "invalid"),
                              ({"human": True, "bot": 99}, "invalid")]:
            data["result"]["summary_0"] = stats
            self.assertEqual(self.lookup("radar", data, ASN)[0]["state"], status)

    @patch("signalloft.ip_sources.sites._Tunnel")
    @patch("signalloft.ip_sources.http.client.HTTPSConnection")
    def test_transport_is_fixed_and_credentials_are_scoped(self, conn, timed):
        tunnel = timed.return_value
        res = tunnel.getresponse.return_value.__enter__.return_value
        conn.return_value.getresponse.return_value.__enter__.return_value = res
        res.status = 200
        res.read.return_value = json.dumps({"ip": IP, "city": "Example", "token": "SECRET"}).encode()
        row = ip_sources.lookup("ipapi", IP, "SECRET")
        self.assertEqual(row["state"], "ok")
        self.assertNotIn("SECRET", json.dumps(row))
        timed.assert_called_once_with("127.0.0.1", 7897, timeout=3)
        tunnel.connect.assert_called_once_with()
        tunnel.set_tunnel.assert_called_once_with("api.ipapi.is", 443, headers={})
        self.assertEqual(tunnel.request.call_args.kwargs["headers"]["Authorization"], "Bearer SECRET")
        self.assertNotIn("SECRET", tunnel.request.call_args.args[1])
        tunnel.finish.assert_called_once()
        res.status = 302
        self.assertEqual(ip_sources.lookup("ripe", IP, "")["state"], "failed")
        conn.assert_called_once_with("127.0.0.1", 7897, timeout=7)
        res.status = 429
        res.getheader.return_value = "180"
        for name in ("ipapi", "layer3", "ipfast", "rir"):
            self.assertEqual(ip_sources.lookup(name, IP, "SECRET")["retry_after"], 180)
        with patch.object(ip_sources.time, "time", return_value=10):
            self.assertEqual(ip_sources.lookup("ipapi", IP, "")["retry_after"], 86390)
        res.status = 200
        res.read.return_value = b"x" * (ip_sources.LIMIT + 1)
        self.assertEqual(ip_sources.lookup("ipapi", IP, "")["state"], "invalid")
        conn.return_value.request.side_effect = TimeoutError("SECRET")
        self.assertEqual(ip_sources.lookup("ipquery", IP, ""), {"state": "timeout"})

    @staticmethod
    def tunnel(error=None, status=200):
        conn = MagicMock(stage="tls")
        conn.connect.side_effect = error
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = status
        response.read.return_value = json.dumps({"ip": IP, "asn": {"asn": ASN}, "token": "SECRET"}).encode()
        response.getheader.return_value = "180"
        return conn

    def test_ipapi_only_retries_upstream_connect_and_uses_one_query(self):
        for error, reason in [(ip_sources.ssl.SSLEOFError(), "tls"), (TimeoutError(), "timeout"),
                              (ConnectionResetError(), "offline")]:
            main, backup = self.tunnel(error), self.tunnel()
            with self.subTest(reason=reason), patch.object(ip_sources.sites, "_Tunnel",
                                                          side_effect=[main, backup]) as make:
                row = ip_sources.lookup("ipapi", IP, "SECRET", port=12345)
                self.assertEqual((row["state"], row["primary_error"], row["asn"]), ("ok", reason, ASN))
                self.assertNotIn("SECRET", json.dumps(row))
                self.assertEqual([c.args for c in make.call_args_list], [("127.0.0.1", 12345)] * 2)
                main.set_tunnel.assert_called_once_with("api.ipapi.is", 443, headers={})
                backup.set_tunnel.assert_called_once_with("sg.ipapi.is", 443, headers={})
                main.request.assert_not_called()
                backup.request.assert_called_once()
                self.assertEqual(backup.request.call_args.args, ("GET", "/?q=" + IP))
                self.assertEqual(backup.request.call_args.kwargs["headers"]["Authorization"], "Bearer SECRET")
                for conn in (main, backup):
                    conn.finish.assert_called_once_with()

    def test_ipapi_never_replays_after_send_or_on_unsafe_connections(self):
        for event, expected in [("cert", "tls"), ("proxy", "offline"), ("write", "offline"),
                                ("headers", "timeout"), ("read", "tls"), ("json", "invalid"),
                                (302, "failed"), (401, "denied"), (403, "denied"),
                                (429, "limited"), (503, "failed")]:
            conn = self.tunnel(status=event if isinstance(event, int) else 200)
            response = conn.getresponse.return_value.__enter__.return_value
            if event == "cert":
                conn.connect.side_effect = ip_sources.ssl.SSLCertVerificationError()
            elif event == "proxy":
                conn.stage = "proxy"
                conn.connect.side_effect = ConnectionResetError()
            elif event == "write":
                conn.request.side_effect = ConnectionResetError()
            elif event == "headers":
                conn.getresponse.side_effect = TimeoutError()
            elif event == "read":
                response.read.side_effect = ip_sources.ssl.SSLEOFError()
            elif event == "json":
                response.read.return_value = b"not-json"
            with self.subTest(event=event), patch.object(ip_sources.sites, "_Tunnel", return_value=conn) as make:
                row = ip_sources.lookup("ipapi", IP, "SECRET")
                self.assertEqual(row["state"], expected)
                self.assertNotIn("primary_error", row)
                make.assert_called_once()
                conn.finish.assert_called_once()

    def test_ipapi_budget_backup_failure_and_anonymous_cooldown(self):
        for status in (429, None):
            primary = self.tunnel(TimeoutError())
            backup = self.tunnel(ConnectionResetError() if not status else None, status)
            with patch.object(ip_sources.sites, "_Tunnel", side_effect=[primary, backup]) as make, \
                    patch.object(ip_sources.time, "monotonic", side_effect=[1, 1, 4, 4, 4, 4]), \
                    patch.object(ip_sources.time, "time", return_value=10):
                row = ip_sources.lookup("ipapi", IP, "")
            self.assertEqual(row["primary_error"], "timeout")
            self.assertEqual([c.kwargs["timeout"] for c in make.call_args_list], [3, 4])
            self.assertEqual(backup.deadline, 8)
            if status:
                self.assertEqual(row["retry_after"], 86390)
                self.assertNotIn("Authorization", backup.request.call_args.kwargs["headers"])
            else:
                self.assertEqual(row["state"], "offline")
                backup.request.assert_not_called()

    def test_ipapi_slow_response_interrupted_at_deadline_is_not_replayed(self):
        conn = self.tunnel()
        conn.getresponse.return_value.__enter__.return_value.read.side_effect = ip_sources.http.client.IncompleteRead(b"{")
        with patch.object(ip_sources.sites, "_Tunnel", return_value=conn) as make, \
                patch.object(ip_sources.time, "monotonic", side_effect=[1, 1, 2, 2, 8]):
            self.assertEqual(ip_sources.lookup("ipapi", IP, "SECRET"), {"state": "timeout"})
        make.assert_called_once()
        conn.request.assert_called_once()


class AggregationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {"paths": {"state_dir": tmp.name}}
        self.key = self.root / "radar.key"
        self.key.write_text("fixture-SECRET")
        self.key.chmod(0o600)
        self.service = ip_quality.ManualLookup(self.cfg)
        self.service.key_store.initialize()
        self.rows = {"radar": {"state": "ok", "bot": 0, "human": 100},
                     "ripe": {"state": "ok", "asns": [ASN]}, "ipapi": {"state": "timeout"},
                     "rir": {"state": "ok", "registered_code": "AU"}}
        patcher = patch.object(ip_sources, "lookup", side_effect=self.fake)
        self.get = patcher.start()
        self.addCleanup(patcher.stop)

    def fake(self, source, target, key, *, port):
        self.assertEqual(port, 7897)
        return self.rows.get(source, {"state": "ok", "asn": ASN})

    def test_partial_then_source_retry_and_separate_cache(self):
        r = self.service.query(IP)
        self.assertEqual(self.get.call_count, len(ip_sources.NAMES))
        self.assertNotIn("SECRET", json.dumps(r))
        self.assertTrue(all(c.args[2] == "" for c in self.get.call_args_list if c.args[0] != "radar"))
        self.assertEqual(r["providers"][-1]["bot"], 0)
        self.get.reset_mock()
        self.rows["ipapi"] = {"state": "ok", "asn": ASN}
        r = self.service.query(IP, source="ipapi")
        self.get.assert_called_once_with("ipapi", IP, "", port=7897)
        self.assertEqual(sum(not p["cached"] for p in r["providers"]), 1)
        self.assertTrue(self.service.query(IP)["cached"])
        with patch.object(ip_quality.time, "monotonic", return_value=10**12):
            with self.assertRaises(ip_quality.QualityError):
                self.service.query(IP, source="ripe")
        self.get.reset_mock()
        self.service.query("1.0.0.1")
        self.assertEqual(self.get.call_count, len(ip_quality.IP_SOURCES))
        self.assertNotIn("radar", [c.args[0] for c in self.get.call_args_list])

    def test_confirmed_origin_allows_radar_before_slow_registration(self):
        radar_started = threading.Event()

        def overlap(source, target, key, *, port):
            if source == "rir":
                self.assertTrue(radar_started.wait(timeout=2))
            elif source == "radar":
                radar_started.set()
            return self.fake(source, target, key, port=port)

        self.get.side_effect = overlap
        self.service.query(IP)
        self.assertEqual([c.args[1] for c in self.get.call_args_list if c.args[0] == "radar"], [ASN])
        self.assertEqual(self.get.call_count, len(ip_sources.NAMES))

    def test_retry_changed_origin_waits_for_explicit_radar_request(self):
        self.service.query(IP)
        self.get.reset_mock()
        self.rows["ripe"] = {"state": "ok", "asns": [15169]}
        result = self.service.query(IP, source="ripe")
        self.get.assert_called_once_with("ripe", IP, "", port=7897)
        self.assertEqual(result["providers"][-1]["state"], "ready")
        self.get.reset_mock()
        self.service.query(IP, source="radar")
        self.get.assert_called_once_with("radar", 15169, "fixture-SECRET", port=7897)

    def test_no_radar_for_multiple_origins_or_unsafe_key(self):
        self.rows["ripe"]["asns"] = [ASN, 15169]
        self.assertEqual(self.service.query(IP)["providers"][-1]["state"], "multiple")
        self.rows["ripe"]["asns"] = [ASN]
        self.key.write_text("untrusted")
        self.key.chmod(0o644)
        self.assertEqual(self.service.query("1.0.0.1")["providers"][-1]["state"], "unconfigured")
        self.key.unlink()
        self.service.change_key({"source": "radar", "remove": True,
                                 "revision": self.service.key_status()["radar"]["revision"]})
        self.assertEqual(self.service.query("9.9.9.9")["providers"][-1]["state"], "unconfigured")
        self.assertNotIn("radar", [c.args[0] for c in self.get.call_args_list])

    def test_quota_blocks_only_that_source_across_ips(self):
        self.rows["ipapi"] = {"state": "limited", "retry_after": 86400}
        self.service.query(IP)
        self.get.reset_mock()
        self.service.query(IP, source="ipapi")
        self.get.assert_not_called()
        self.service.query("1.0.0.1")
        self.assertEqual(sorted(c.args[0] for c in self.get.call_args_list),
                         ["abuse", "ip2location", "ipfast", "iplocate", "ipquery", "layer3", "proxycheck", "ripe", "rir"])

    def test_fallback_requires_unanimous_known_asns(self):
        for name in ("ripe", "layer3", "ipfast", "abuse", "iplocate"):
            self.rows[name] = {"state": "offline"}
        self.rows["proxycheck"] = {"state": "ok", "asn": 15169}
        result = self.service.query(IP)
        self.assertEqual(result["asns"], [])
        self.assertEqual(result["providers"][-1]["state"], "no_asn")
        self.rows["proxycheck"] = {"state": "offline"}
        result = self.service.query("1.0.0.1")
        self.assertEqual(result["asns"], [ASN])
        self.assertEqual(result["providers"][-1]["state"], "ok")
        self.rows["ip2location"] = {"state": "timeout"}
        self.assertEqual(self.service.query("9.9.9.9")["asns"], [])

    @patch("signalloft.ip_probe.resolve")
    @patch("signalloft.ip_probe.observe")
    def test_node_replaced_during_lookup_discards_binding(self, observe, resolve):
        ref = "a" * 64
        observe.return_value = {"node_ref": ref, "echoes": [{"ip": IP}]}
        obs = self.service.observe({"kind": "node", "ref": ref})
        resolve.side_effect = [{}, ip_probe.ProbeError("changed")]
        with self.assertRaises(ip_quality.QualityError) as error:
            self.service.query(IP, observation=obs["id"])
        self.assertEqual(error.exception.status, 409)
        self.assertNotIn("observation", self.service.query(IP))

    def test_busy_duplicate_before_any_request(self):
        with self.service.busy, self.assertRaises(ip_quality.QualityError) as error:
            self.service.query(IP)
        self.assertEqual(error.exception.status, 409)
        self.get.assert_not_called()

    @patch("signalloft.ip_probe.observe")
    @patch("signalloft.network._profile")
    def test_recall_uses_only_completed_bound_reports_and_does_not_refresh_them(self, profile, observe):
        doc = {"proxies": [{"name": "Test", "type": "ss", "server": "fixture.invalid"}]}
        profile.return_value = doc
        ref = next(network.published_nodes(doc))[0]
        observe.return_value = {"node_ref": ref, "echoes": [{"ip": IP}], "binding": "stable"}
        handle = self.service.observe({"kind": "node", "ref": ref})["id"]
        self.assertEqual(self.service.recall([handle]), {})
        report = self.service.query(IP, observation=handle)
        self.service.observations.clear()
        self.service.reports.clear()
        self.get.reset_mock()
        with self.service.busy:
            self.assertEqual(self.service.recall([handle, "a"*22]), {handle: report})
        with self.assertRaises(ip_quality.QualityError):
            self.service.query(IP, observation=handle)
        doc["proxies"][0]["server"] = "replacement.invalid"
        self.assertEqual(self.service.recall([handle]), {})
        doc["proxies"][0]["server"] = "fixture.invalid"
        with patch("signalloft.ip_quality.time.monotonic", return_value=10**20):
            self.assertEqual(self.service.recall([handle]), {})
        self.get.assert_not_called()
        observe.assert_called_once()

    @patch("signalloft.ip_probe.observe")
    @patch("signalloft.network._profile")
    def test_recall_preserves_exit_and_checks_during_provider_outage(self, profile, observe):
        profile.return_value = {"proxies": [{"name": "Test", "type": "ss", "server": "fixture.invalid"}]}
        ref = next(network.published_nodes(profile.return_value))[0]
        observe.return_value = {"node_ref": ref, "echoes": [{"ip": IP}], "binding": "stable",
                                "checks": [{"id": "claude", "state": "normal"}]}
        handle = self.service.observe({"kind": "node", "ref": ref, "services": ["claude"]})["id"]
        self.rows = {name: {"state": "timeout"} for name in ip_quality.IP_SOURCES}
        report = self.service.query(IP, observation=handle)
        self.assertFalse(any(p["state"] == "ok" for p in report["providers"]))
        self.get.reset_mock()
        recovered = self.service.recall([handle])[handle]
        self.assertEqual(recovered["ip"], IP)
        self.assertEqual(recovered["observation"]["checks"], observe.return_value["checks"])
        self.get.assert_not_called()
        observe.assert_called_once()

    @patch("signalloft.ip_probe.observe")
    def test_observations_select_only_real_echo_and_check_version(self, observe):
        doc = {"proxies": [{"name": "Test", "type": "ss", "server": "test.invalid", "password": "SECRET"}]}
        (ref, _), = network.published_nodes(doc)
        observe.return_value = {"node_ref": ref, "echoes": [{"ip": IP}, {"ip": "1.0.0.1"}]}
        obs = self.service.observe({"kind": "node", "ref": ref})
        self.get.assert_not_called()
        with self.assertRaises(ip_quality.QualityError):
            self.service.query("8.8.8.8", observation=obs["id"])
        self.get.assert_not_called()
        with patch.object(network, "_profile", return_value=doc):
            r = self.service.query(IP, observation=obs["id"])
            self.assertNotIn("SECRET", json.dumps(r))
            self.assertEqual(r["observation"]["node_ref"], ref)
            self.assertNotIn("observation", self.service.query(IP))
            doc["proxies"][0]["password"] = "REPLACED"
            with self.assertRaises(ip_quality.QualityError):
                self.service.query(IP, observation=obs["id"])


class ObservationTest(unittest.TestCase):
    def setUp(self):
        self.raw = {"name": "Test", "type": "ss", "server": "test.invalid"}
        self.doc = {"proxies": [self.raw]}
        self.ref = next(network.published_nodes(self.doc))[0]
        self.cfg = {"clash": {"binary": "/test/fake"}}

    @patch("signalloft.ip_probe.clash_api.request")
    @patch("signalloft.network._profile")
    def test_reject_group_unloaded_and_dependencies(self, profile, live):
        profile.return_value = self.doc
        live.return_value = {"proxies": {}}
        with self.assertRaises(ip_probe.ProbeError):
            ip_probe.resolve(self.cfg, self.ref)
        live.return_value = {"proxies": {"Test": {"all": ["A"]}}}
        with self.assertRaises(ip_probe.ProbeError):
            ip_probe.resolve(self.cfg, self.ref)
        live.return_value = {"proxies": {"Test": {"type": "Shadowsocks"}}}
        self.assertEqual(ip_probe.resolve(self.cfg, self.ref), self.raw)
        for key, value in [("dialer-proxy", "hop"), ("name", "DIRECT"), ("type", "direct")]:
            profile.return_value = {"proxies": [{**self.raw, key: value}]}
            ref = next(network.published_nodes(profile.return_value))[0]
            with self.assertRaises(ip_probe.ProbeError):
                ip_probe.resolve(self.cfg, ref)
        self.assertTrue(all(call.args[1] == "/proxies" and "method" not in call.kwargs
                            for call in live.call_args_list))

    @patch("signalloft.ip_probe.ip_sources.request")
    def test_web_and_node_have_distinct_egress_and_no_fallback(self, request):
        request.side_effect = lambda host, *a, **kw: IP if host == "api.ipify.org" else "1.0.0.1"
        result = ip_probe.observe(self.cfg, None)
        self.assertEqual([e["ip"] for e in result["echoes"]], [IP, "1.0.0.1"])
        self.assertTrue(all(c.kwargs["port"] == 7897 for c in request.call_args_list))
        request.reset_mock()
        request.side_effect = TimeoutError()
        with patch.object(ip_probe, "resolve", return_value=self.raw) as resolve, \
                patch.object(ip_probe, "_isolated", return_value=contextlib.nullcontext((12345, "auth"))):
            result = ip_probe.observe(self.cfg, self.ref)
        self.assertEqual(resolve.call_count, 2)
        self.assertTrue(all("ip" not in e for e in result["echoes"]))
        self.assertEqual(request.call_count, 2)
        self.assertTrue(all(c.kwargs["auth"] == "auth" and c.kwargs["port"] == 12345
                            for c in request.call_args_list))

    def test_cleanup_on_startup_failure_no_config_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ip_probe.isolated, "_runtime", return_value=tmp), \
                patch.object(ip_probe.isolated, "free_port", return_value=8123), \
                patch.object(ip_probe.isolated, "_ready", side_effect=RuntimeError("SECRET")), \
                patch.object(ip_probe.subprocess, "Popen") as start:
            proc = start.return_value
            proc.stdin = io.BytesIO()
            proc.poll.return_value = None
            proc.wait.side_effect = [subprocess.TimeoutExpired("fake", 3), 0]
            with self.assertRaises(RuntimeError):
                with ip_probe._isolated(self.cfg, {**self.raw, "token": "SECRET"}):
                    self.fail("should not start")
            self.assertTrue(proc.stdin.closed)
            proc.kill.assert_called_once()
            self.assertEqual(proc.wait.call_count, 2)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertNotIn("SECRET", str(start.call_args))
            self.assertEqual(start.call_args.args[0][1:3], ["-f", "-"])
        cfg = ip_probe.isolated.configuration(self.raw, 8123, "SECRET", [])
        self.assertEqual(cfg["rules"][-1], "MATCH,REJECT")
        self.assertFalse(cfg["allow-lan"])
        self.assertFalse(cfg["tun"]["enable"])
        self.assertTrue(cfg["authentication"])
        self.assertEqual(len(cfg["proxies"]), 1)
        self.assertEqual(cfg["proxies"][0]["name"], "CHECK")
        self.assertTrue(all(x.startswith("https://") for x in cfg["dns"]["nameserver"]))

    @patch("signalloft.local.subprocess.check_output")
    def test_disk_must_match(self, info):
        import plistlib
        self.assertIsNone(ip_probe.isolated._runtime({}))
        info.assert_not_called()
        volume = {"mount": "/example/disk", "uuid": "expected"}
        info.return_value = plistlib.dumps({"MountPoint": volume["mount"], "VolumeUUID": "other"})
        with self.assertRaises(ip_probe.isolated.IsolationError):
            ip_probe.isolated._runtime({"local": {"external_volume": volume}})
