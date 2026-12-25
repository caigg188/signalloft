import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import yaml

from signalloft import importer, network, sources, util
from signalloft.config import current_profile_path, DEFAULT_RULES, DEFAULT_BASE
from signalloft.refresh import RefreshManager
from signalloft.state import ProfileChanged, StateStore


class NetworkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {
            "paths": {"state_dir": tmp.name, "sources_dir": str(self.root / "sources.d")},
            "clash": {"data_dir": tmp.name}, "fetch_proxy": "http://127.0.0.1:1",
            "sources": [{"id": "one", "label": "A", "url": "https://example.invalid/private"}],
        }
        self.store = StateStore(self.cfg)
        nodes, _ = sources.canonicalize_nodes(
            "one", "A", [{"name": "[vless]美国|家庭|x2", "type": "vless", "server": "private.invalid"}])
        node = nodes[0]
        self.name = node.name
        self.store.save_source_cache("one", {"nodes": [sources.node_to_dict(node)]})
        self.doc = {"proxies": [node.proxy], "proxy-groups": [{"name": "AI", "proxies": [self.name]}],
                    "rules": ["MATCH,AI"], "dns": {"nameserver": ["https://dns.example.org/query?key=private"]}}
        current_profile_path(self.cfg).write_text(yaml.safe_dump(self.doc))

    @patch("signalloft.network._run", return_value="")
    @patch("signalloft.clash_api.request")
    def test_dashboard_resolves_nested_groups_and_strips_secrets(self, get, run):
        self.doc["proxy-groups"][0]["proxies"] = ["US"]
        self.doc["proxy-groups"].append({"name": "US", "type": "select", "hidden": True, "proxies": [self.name]})
        current_profile_path(self.cfg).write_text(yaml.safe_dump(self.doc))
        baseline = {"history": [{"time": "2026-12-15T10:00:00+08:00", "delay": 71}]}
        get.side_effect = [{"proxies": {"AI": {"now": "US", "all": ["US"]},
                                        "US": {"now": self.name, "all": [self.name]},
                                        self.name: {"id": "private", "type": "Vless", "alive": True,
                                                    "history": [{"delay": 412}],
                                                    "extra": {network.TARGETS["latency"]: baseline}}}},
                           {"mode": "rule"}]
        r = network.snapshot(self.cfg, self.store)
        self.assertEqual([g["name"] for g in r["groups"]], ["AI"])
        self.assertEqual([g["name"] for g in r["hidden_groups"]], ["US"])
        self.assertEqual(r["hidden_groups"][0]["kind"], "select")
        self.assertEqual(r["hidden_groups"][0]["path"], ["US", self.name])
        self.assertEqual(r["hidden_groups"][0]["members"], 1)
        self.assertTrue(r["hidden_groups"][0]["hidden"])
        self.assertEqual(r["groups"][0]["path"], ["AI", "US", self.name])
        self.assertEqual(r["groups"][0]["target"], self.name)
        n = r["nodes"][0]
        self.assertEqual((n["delay"], n["source"], n["country"], n["multiplier"]), (71, "A", "US", 2))
        self.assertNotIn("private", json.dumps(r))
        self.assertEqual(r["dns"]["servers"], ["dns.example.org"])
        self.assertEqual(network._resolve("a", {"a": {"now": "b"}, "b": {"now": "a"}})[1], "")
        self.assertEqual(network._resolve("missing", {})[1], "")

    @patch("signalloft.clash_api.request")
    def test_policy_summary_keeps_google_separate_even_with_inline_geosite(self, get):
        get.return_value = {}
        for google in ("GEOSITE,google", "RULE-SET,signalloft-google"):
            self.doc["rules"] = [
                "GEOSITE,category-ai-cn,DIRECT", "RULE-SET,signalloft-category-ai-non-cn,🤖 AI",
                google + ",🔍 Google", "GEOSITE,cn,DIRECT", "GEOIP,CN,DIRECT,no-resolve", "MATCH,🚀 节点选择",
            ]
            current_profile_path(self.cfg).write_text(yaml.safe_dump(self.doc))
            result = network.snapshot(self.cfg, self.store, include_system=False)
            self.assertEqual(result["policies"], {
                "cn": "DIRECT", "category-ai-cn": "DIRECT", "category-ai-!cn": "🤖 AI",
                "google": "🔍 Google", "MATCH": "🚀 节点选择",
            })

    @patch("signalloft.clash_api.request")
    def test_global_exit_requires_verified_published_target(self, get):
        proxies = {"AI": {"now": self.name, "all": [self.name]},
                   self.name: {"id": "private", "type": "Vless"},
                   "external": {"id": "external", "type": "Vless"}}

        def target(name, mode="global"):
            proxies["GLOBAL"] = {"now": name, "all": ["AI", "DIRECT", "external"]}
            get.side_effect = [{"proxies": proxies}, {"mode": mode}]
            return network.snapshot(self.cfg, self.store, include_system=False)["global_target"]

        self.assertEqual(target("AI"), self.name)
        for name in ("DIRECT", "external", "missing", "GLOBAL"):
            self.assertEqual(target(name), "")
        self.assertEqual(target("AI", "rule"), "")
        with patch("signalloft.network.verge.runtime_evidence", return_value=""):
            self.assertEqual(target("AI"), "")

    @patch("signalloft.clash_api.request")
    def test_connection_fields(self, get):
        get.return_value = {"connections": [{"id": "private", "metadata": {"host": "site.example",
                             "processPath": "private", "sourceIP": "private"}, "chains": ["US", "AI"]},
                             {"metadata": {"host": "private@example.org/path"}}],
                            "downloadTotal": 200, "uploadTotal": 10}
        r = network.connections(self.cfg)
        self.assertNotIn("private", json.dumps(r))
        self.assertEqual((r["items"][0]["host"], r["down"]), ("site.example", 200))
        get.return_value = None
        self.assertFalse(network.connections(self.cfg)["connected"])

    @patch("signalloft.clash_api.request")
    def test_fixed_targets_and_no_proxy_switch(self, get):
        for name, kind in [("missing", "latency"), (self.name, "https://untrusted.invalid"),
                           ("DIRECT", "connectivity"), ([], "latency")]:
            with self.assertRaises(ValueError):
                network.probe(self.cfg, name, kind)
        get.assert_not_called()
        for kind, url in network.TARGETS.items():
            sample = {"delay": 45, "time": "2026-12-15T10:00:00+08:00"}
            get.side_effect = [{"id": "one", "type": "Vless"}, {"delay": 45},
                               {"id": "one", "type": "Vless", "extra": {url: {"history": [sample], "alive": True}}}]
            result = network.probe(self.cfg, self.name, kind)
            self.assertEqual((result["state"], result["delay"]), ("passed", 45))
            path = urlsplit(get.call_args_list[-2].args[1])
            self.assertTrue(path.path.startswith("/proxies/") and path.path.endswith("/delay"))
            self.assertEqual(parse_qs(path.query)["expected"], ["204"])
            self.assertEqual(parse_qs(path.query)["url"], [url])
        get.side_effect = None
        get.return_value = None
        self.assertIsNone(network.probe(self.cfg, self.name, "latency")["delay"])

    def test_positive_delay_without_new_matching_history_cannot_pass(self):
        url = network.TARGETS["cloudflare"]
        history = [{"time": f"2026-12-15T10:00:{i:02d}+08:00", "delay": 22} for i in range(12)]

        def proxy(samples, alive=True, identifier="one"):
            return {"id": identifier, "extra": {url: {"alive": alive, "history": samples}}}

        before = proxy(history[:10])
        rotated = proxy(history[1:11])
        self.assertEqual(network._verdict(before, rotated, url, 22), "passed")
        rejected = proxy(history[1:10] + [{**history[10], "delay": 0}], False)
        self.assertEqual(network._verdict(before, rejected, url, 22), "failed")
        for after in [None, {}, before, proxy(history[2:]), proxy(history[1:11], False),
                      proxy(history[1:11], identifier="new"), proxy(history[:9] + [history[-1]])]:
            self.assertEqual(network._verdict(before, after, url, 22), "unknown")
        self.assertEqual(network._verdict(before, rotated, url, 44), "unknown")
        self.assertEqual(network._verdict(before, rotated, "other", 22), "unknown")

    def test_probe_uses_only_current_index_and_verifies_file(self):
        path = current_profile_path(self.cfg)
        text = path.read_text()
        version = util.sha256_text(text)
        self.store.replace({"profile_hash": version,
                            "usage_index": {"hash": version, "owners": {self.name: "one"}},
                            "served_usage_index": {"hash": "old", "owners": {"removed": "one"}},
                            "clash": {"last_served_hash": "old"}})
        with patch("signalloft.clash_api.request", return_value=None) as get, patch("yaml.load") as parse:
            network.probe(self.cfg, self.name, "latency", store=self.store, version=version)
            get.reset_mock()
            with self.assertRaises(ValueError):
                network.probe(self.cfg, "removed", "latency", store=self.store, version=version)
            for raw in (text.replace("private.invalid", "changed.invalid"), "proxies: [", ""):
                path.write_text(raw)
                with self.assertRaises(ProfileChanged):
                    network.probe(self.cfg, self.name, "latency", store=self.store, version=version)
            path.unlink()
            with self.assertRaises(ProfileChanged):
                network.probe(self.cfg, self.name, "latency", store=self.store)
            get.assert_not_called()
            parse.assert_not_called()

    def test_legacy_names_are_shared_only_for_one_file_version(self):
        path = current_profile_path(self.cfg)
        version = util.sha256_text(path.read_text())
        with patch("yaml.load", wraps=yaml.load) as parse, ThreadPoolExecutor(4) as workers:
            self.assertEqual(list(workers.map(self.store.probe_version, [self.name] * 12)), [version] * 12)
            self.assertEqual(parse.call_count, 1)
            path.write_text("proxies: [{name: other}]\n")
            with self.assertRaises(ProfileChanged):
                self.store.probe_version(self.name, version)
            with self.assertRaises(ValueError):
                self.store.probe_version(self.name)
            self.assertNotEqual(self.store.probe_version("other"), version)
            self.assertEqual(parse.call_count, 2)
            path.write_text("proxies: [")
            with self.assertRaises(ProfileChanged):
                self.store.probe_version("other")

    @patch("signalloft.clash_api.request", return_value=None)
    def test_probe_rejects_inconsistent_published_index(self, get):
        version = util.sha256_text(current_profile_path(self.cfg).read_text())
        self.store.replace({"profile_hash": version, "usage_index": {"hash": "old", "owners": {self.name: "one"}}})
        with self.assertRaises(ProfileChanged):
            network.probe(self.cfg, self.name, "latency", store=self.store)
        get.assert_not_called()

    def test_delay_column_only_uses_newest_gstatic_record(self):
        self.assertIsNone(network._latency({"history": [{"delay": 77}]})["delay"])
        info = {"extra": {
            network.TARGETS["latency"]: {"history": [{"time": "2026-12-15T01:00:00Z", "delay": 25}]},
            "http://www.gstatic.com/generate_204": {
                "history": [{"time": "2026-12-15T10:00:00+08:00", "delay": 35}]},
            network.TARGETS["cloudflare"]: {"history": [{"time": "2026-12-15T11:00:00Z", "delay": 3}]},
        }}
        self.assertEqual(network._latency(info)["delay"], 35)
        self.assertEqual(network._latency(info)["baseline"], "HTTP")

    @patch("signalloft.clash_api.request")
    def test_dns_no_fake_or_private_addresses(self, get):
        get.return_value = {"Status": 0, "Answer": [{"type": 1, "data": "198.18.0.2"},
                                                     {"type": 1, "data": "127.0.0.1"}]}
        self.assertFalse(network.diagnose(self.cfg, "dns")["available"])
        get.return_value["Answer"].append({"type": 1, "data": "1.1.1.1"})
        self.assertEqual(network.diagnose(self.cfg, "dns")["servers"], ["1.1.1.1"])
        with self.assertRaises(ValueError):
            network.diagnose(self.cfg, "custom")

    @patch("signalloft.network.http.client.HTTPSConnection")
    def test_web_tunnel_and_allowlist(self, factory):
        conn = factory.return_value
        resp = conn.getresponse.return_value.__enter__.return_value
        resp.status = 200
        resp.read.return_value = b"ip=1.1.1.1\nloc=AU\nother=private"
        r = network.diagnose(self.cfg, "web")
        self.assertEqual(r["ip"], "1.1.1.1")
        self.assertNotIn("private", json.dumps(r))
        factory.assert_called_once_with("127.0.0.1", 7897, timeout=8)
        conn.set_tunnel.assert_called_once_with("www.cloudflare.com", 443)
        resp.status = 302
        self.assertFalse(network.diagnose(self.cfg, "web")["available"])

    @patch("signalloft.network._run")
    def test_macos_state_only(self, run):
        run.side_effect = ["HTTPEnable : 1\nHTTPProxy : 127.0.0.1\nHTTPPort : 7897\n",
                           "interface: en0\ngateway: 192.0.2.1", "192.0.2.2\n", "n127.0.0.1:18082\n"]
        data = network.local_network(proxy_ports=[18080, 18082])
        self.assertEqual(data["local"], "192.0.2.2")
        self.assertTrue(data["proxies"]["HTTP"]["enabled"])
        self.assertFalse(data["proxies"]["HTTPS"]["enabled"])
        self.assertEqual([p["port"] for p in data["ports"] if p["listening"]], [18082])

    def test_system_commands_are_scoped_to_visible_fields(self):
        outputs = {"scutil": "HTTPEnable : 1\nHTTPProxy : 127.0.0.1\nHTTPPort : 7897\n",
                   "route": "interface: en0\ngateway: 192.0.2.1", "ipconfig": "192.0.2.2",
                   "lsof": "n127.0.0.1:18082\n"}
        with patch("signalloft.network._run", side_effect=lambda cmd, *args: outputs[Path(cmd).name]) as run:
            self.assertEqual(network.local_network("exits")["ports"], [])
            self.assertEqual([Path(c.args[0]).name for c in run.call_args_list], ["scutil"])
            original = network.local_network(proxy_ports=[18080, 18082])
            self.assertIn("-iTCP:18080,18082", run.call_args.args)
            for view, commands, fields in [
                ("home", ["scutil", "route", "ipconfig"], ["available", "proxies", "local", "interface", "gateway"]),
                ("exits", ["scutil", "lsof"], ["available", "proxies", "ports"]),
            ]:
                run.reset_mock()
                result = network.local_network(view, proxy_ports=[18080, 18082])
                self.assertEqual([Path(c.args[0]).name for c in run.call_args_list], commands)
                for field in fields:
                    self.assertEqual(result[field], original[field])
            run.reset_mock()
            with self.assertRaises(ValueError):
                network.local_network("invalid")
            run.assert_not_called()

    @patch("signalloft.build.validate_profile_text", return_value=(True, "ok"))
    @patch("signalloft.subscriptions.fetch")
    def test_import_named_profile_only_and_no_overwrite(self, fetch, validate):
        self.cfg["server"] = {"port": 7910, "sub_token": "test"}
        self.cfg["paths"].update(rules=str(DEFAULT_RULES), base=str(DEFAULT_BASE))
        self.cfg["clash"]["binary"] = "/unused"
        imports = importer.Imports(RefreshManager(self.cfg, self.store))
        profile = {"items": [{"uid": "new-id", "name": "New", "type": "remote", "url": "https://example.invalid/new"}]}
        (self.root / "profiles.yaml").write_text(yaml.safe_dump(profile))
        for bad in ["../bad", "one", "x"]:
            with self.assertRaises(ValueError):
                imports.named(bad, "Example", "New")
        fetch.assert_not_called()
        fetch.return_value = sources.SourceFetch(True, body="proxies: []")
        with self.assertRaises(ValueError):
            imports.named("new", "Example", "New")
        fetch.return_value = sources.SourceFetch(True, body="trojan://test@external.invalid:443#Japan")
        imports.named("new", "Example", "New")
        target = self.root / "sources.d/new.yaml"
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(yaml.safe_load(target.read_text())["fetch_order"], ["direct", "proxy"])
        with self.assertRaises(ValueError):
            imports.named("new", "Another", "New")
        self.assertEqual(fetch.call_count, 2)
