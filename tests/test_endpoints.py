import contextlib
import http.client
import io
import os
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from scripts import add_source
from signalloft import clash_api, config, ip_probe, ip_quality, ip_services, ip_sources, network, sites, usage_meter
from signalloft.refresh import RefreshManager
from signalloft.server import SignalLoftApp
from signalloft.state import StateStore


class ControllerOriginTest(unittest.TestCase):
    def test_default_tcp_and_tls_validation(self):
        for url, host, port in ((None, "127.0.0.1", 9097), ("http://localhost/", "localhost", 9097),
                                ("http://[::1]:9111", "::1", 9111)):
            with self.subTest(url=url):
                conn, session = clash_api._connect({"api": url} if url else {}, 2)
                self.assertIs(type(conn), http.client.HTTPConnection)
                self.assertEqual((conn.host, conn.port, session), (host, port, "tcp"))
        conn, _ = clash_api._connect({"api": "https://controller.invalid/"}, 3)
        self.assertIsInstance(conn, http.client.HTTPSConnection)
        self.assertEqual((conn.host, conn.port, conn.timeout), ("controller.invalid", 443, 3))
        self.assertTrue(conn._context.check_hostname)
        self.assertEqual(conn._context.verify_mode, ssl.CERT_REQUIRED)

    @patch("http.client.HTTPConnection")
    @patch("http.client.HTTPSConnection")
    def test_invalid_origin_sends_nothing_and_tls_failure_never_downgrades(self, tls, plain):
        for api in ("http://192.0.2.1", "http://other.invalid", "http://127.0.0.1:0", "ftp://127.0.0.1",
                    "https://user@controller.invalid", "https://[::1]bad", "https://localhost/path",
                    "http://localhost?key=x", "https://localhost#x", "https://localhost:99999",
                    "https://localhost:", "http://local\nhost", "localhost:9097", "", None, {}):
            with self.subTest(api=api):
                self.assertIsNone(clash_api.request({"clash": {"api": api, "secret": "fixture"}}, "/version"))
        plain.assert_not_called()
        tls.assert_not_called()
        tls.return_value.request.side_effect = ssl.SSLCertVerificationError()
        cfg = {"clash": {"api": "https://controller.invalid:8443", "secret": "fixture"}}
        self.assertIsNone(clash_api.request(cfg, "/version", timeout=2))
        tls.assert_called_once_with("controller.invalid", 8443, timeout=2)
        tls.return_value.close.assert_called_once()
        plain.assert_not_called()


class MixedPortTest(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.cfg = {"paths": {"state_dir": self.tmp}, "clash": {"mixed_port": 8123},
                    "fetch_proxy": "http://127.0.0.1:8111", "server": {"sub_token": "sub", "ui_token": "ui"}}

    def test_status_shares_port_and_hides_controller_details(self):
        path = Path(self.tmp) / "config.yaml"
        self.cfg["clash"]["api"] = "http://127.0.0.1:9097?key=private"
        self.cfg["paths"]["log"] = str(path.with_suffix(".log"))
        path.write_text(yaml.safe_dump(self.cfg))
        cfg = config.load_config(path)
        store = StateStore(cfg)
        app = SignalLoftApp(cfg, store, RefreshManager(cfg, store))
        with patch("http.client.HTTPConnection") as plain:
            clash = app.status()["clash"]
            plain.assert_not_called()
        self.assertFalse(clash["connected"])
        self.assertEqual(clash["mixed_port"], 8123)
        self.assertNotIn("api", clash)

    def test_missing_default_invalid_setting_fails_only_daily_path(self):
        path = Path(self.tmp) / "config.yaml"
        path.write_text(yaml.safe_dump({**self.cfg, "clash": {}}))
        self.assertEqual(config.load_config(path)["clash"]["mixed_port"], 7897)
        for bad in (None, 0, -1, 65536, True, "7897", 1.5):
            with self.subTest(bad=bad):
                self.assertIsNone(config.mixed_port({"clash": {"mixed_port": bad}}))
        path.write_text(yaml.safe_dump({**self.cfg, "clash": {"mixed_port": False}}))
        with self.assertLogs("signalloft.config", level="WARNING"):
            invalid = config.load_config(path)
        self.assertIsNone(invalid["clash"]["mixed_port"])
        self.assertEqual(invalid["fetch_proxy"], self.cfg["fetch_proxy"])
        with (patch.object(sites, "_Tunnel") as tunnel, patch("http.client.HTTPSConnection") as tls,
              patch.object(network, "_run") as run):
            self.assertFalse(network.diagnose(invalid, "web")["available"])
            self.assertEqual(sites.check(invalid, "cf")["state"], "proxy")
            self.assertIsNone(ip_services._daily(invalid, "example.invalid"))
            with self.assertRaises(ip_probe.ProbeError):
                ip_probe.observe(invalid, None)
            row = ip_quality.ManualLookup(invalid)._fetch("ipquery", "192.0.2.1", "")
            self.assertEqual(row["state"], "offline")
            self.assertEqual(usage_meter.client_processes(None), {})
            tunnel.assert_not_called()
            tls.assert_not_called()
            run.assert_not_called()

    @patch("signalloft.clash_api.request")
    @patch("signalloft.sites._Tunnel")
    def test_daily_path_correlates_only_configured_port(self, tunnel, get):
        conn = tunnel.return_value
        conn.sock.getsockname.return_value = ("127.0.0.1", 51234)
        conn.getresponse.return_value.__enter__.return_value.status = 204
        meta = {"sourceIP": "127.0.0.1", "sourcePort": 51234, "host": sites.SITES["cf"].host,
                "destinationPort": 443}
        get.return_value = {"connections": [{"metadata": dict(meta, inboundPort=p), "chains": [str(p)]}
                                            for p in (7897, 8111, 8123)]}
        self.assertEqual(network.diagnose(self.cfg, "cf")["route"]["chain"], ["8123"])
        self.assertEqual(ip_services._daily(self.cfg, meta["host"])["chain"], ["8123"])
        self.assertEqual([c.args for c in tunnel.call_args_list], [("127.0.0.1", 8123)] * 2)

    @patch("http.client.HTTPSConnection", side_effect=OSError)
    def test_web_ip_sources_and_isolated_echo_ports_are_independent(self, tls):
        network.diagnose(self.cfg, "web")
        ip_probe.observe(self.cfg, None)
        self.assertEqual([c.args for c in tls.call_args_list], [("127.0.0.1", 8123)] * 3)
        service = ip_quality.ManualLookup(self.cfg)
        with patch.object(sites, "_Tunnel", side_effect=OSError) as tunnel:
            for name in ip_sources.NAMES:
                with self.subTest(provider=name):
                    tls.reset_mock()
                    tunnel.reset_mock()
                    service._fetch(name, 64496 if name == "radar" else "192.0.2.1", "fixture")
                    calls = tls.call_args_list + tunnel.call_args_list
                    self.assertEqual([c.args for c in calls], [("127.0.0.1", 8123)])
        tls.reset_mock()
        with (patch.object(ip_probe, "resolve", return_value={"type": "ss"}),
              patch.object(ip_probe, "_isolated", return_value=contextlib.nullcontext((45678, "auth")))):
            ip_probe.observe(self.cfg, "node")
        self.assertEqual([c.args for c in tls.call_args_list], [("127.0.0.1", 45678)] * 2)

    @patch("signalloft.network._run")
    def test_usage_helper_filters_both_sides(self, run):
        run.return_value = ("p1\ncClient\nn127.0.0.1:51234->127.0.0.1:8123\n"
                            "p2\ncOther\nn127.0.0.1:51234->127.0.0.1:7897\n")
        inbound = config.mixed_port(self.cfg)
        meta = {"sourceIP": "127.0.0.1", "sourcePort": 51234, "network": "tcp"}
        self.assertEqual(usage_meter.client_port(dict(meta, inboundPort=7897), inbound), "")
        self.assertEqual(usage_meter.client_port(dict(meta, inboundPort="8123"), inbound), "51234")
        self.assertEqual(usage_meter.client_processes(inbound), {"51234": "Client"})
        self.assertIn("-iTCP@127.0.0.1:8123", run.call_args.args)


class AddSourceTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = root / "custom-verge"
        data.mkdir()
        self.profiles = data / "profiles.yaml"
        self.source = {"type": "remote", "uid": "one", "name": "A", "url": "https://example.invalid/private"}
        self.cfg = {"server": {"sub_token": "sub", "ui_token": "ui"}, "clash": {"data_dir": str(data)},
                    "paths": {"state_dir": str(root)}}
        self.path = root / "config.yaml"
        self.path.write_text(yaml.safe_dump(self.cfg))

    def test_duplicate_names_never_pick_first_and_uid_selects_exactly(self):
        other = {**self.source, "uid": "two", "url": "https://example.invalid/other"}
        self.profiles.write_text(yaml.safe_dump({"items": [self.source, other]}))
        with self.assertRaisesRegex(SystemExit, "--from-clash-verge-uid"):
            add_source.clash_verge_url(self.cfg, "A", None)
        argv = ["add-source", "--id", "aa", "--label", "A", "--dry-run", "--from-clash-verge-uid", "two"]
        out = io.StringIO()
        with (patch.dict(os.environ, SIGNALLOFT_CONFIG=str(self.path)), patch.object(sys, "argv", argv),
              patch.object(add_source.importer, "Imports") as imports, contextlib.redirect_stdout(out)):
            imports.return_value.preview.return_value = {"format": "yaml", "nodes": [], "skipped": [], "ticket": "x"}
            self.assertEqual(add_source.main(), 0)
        self.assertEqual(imports.return_value.preview.call_args.args[0]["value"], other["url"])
        imports.return_value.commit.assert_not_called()
        self.assertNotIn("example.invalid", out.getvalue())

    def test_legacy_profile_and_invalid_or_ambiguous_entries(self):
        with patch.object(add_source, "load_yaml") as read, self.assertRaisesRegex(SystemExit, "clash.data_dir"):
            add_source.clash_verge_url({"clash": {"data_dir": ""}}, "A", None)
        read.assert_not_called()
        legacy = dict(self.source)
        del legacy["uid"]
        self.profiles.write_text(yaml.safe_dump({"items": [None, legacy, dict(self.source, type="local")]}))
        self.assertEqual(add_source.clash_verge_url(self.cfg, "A", None), legacy["url"])
        self.profiles.write_text(yaml.safe_dump({"items": [self.source, dict(self.source, url=None)]}))
        for name, uid in (("A", None), (None, "one"), (None, "missing")):
            with self.assertRaises(SystemExit):
                add_source.clash_verge_url(self.cfg, name, uid)
        for text in ("[", "items: 1", "items: [{type: remote, name: A, url: 'http://example.invalid/private'}]"):
            self.profiles.write_text(text)
            with self.assertRaises(SystemExit) as exc:
                add_source.clash_verge_url(self.cfg, "A", None)
            self.assertNotIn("private", str(exc.exception))
