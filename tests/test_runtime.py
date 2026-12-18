import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from signalloft import ip_probe, monitor, network, sources, usage_meter, util, verge
from signalloft.config import current_profile_path
from signalloft.state import StateStore


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {
            "paths": {"state_dir": tmp.name, "sources_dir": str(self.root / "sources.d")},
            "server": {"port": 7910, "sub_token": "opaque-credential"},
            "clash": {"data_dir": tmp.name, "ai_group": "AI"},
            "sources": [{"id": "one", "kind": "manual", "label": "A", "items": []}],
        }
        self.store = StateStore(self.cfg)
        self.setup = verge.Setup(self.cfg, self.store)
        self.path = current_profile_path(self.cfg)
        self.nodes, _ = sources.canonicalize_nodes("one", "A", [
            {"name": "美国", "type": "ss", "server": "old.invalid", "port": 443, "password": "opaque-old"}
        ])
        self.node = self.nodes[0]
        self.name = self.node.name
        self.doc = {
            "proxies": [self.node.proxy],
            "proxy-groups": [{"name": "AI", "type": "select", "proxies": [self.name]}],
        }
        self.runtime = {
            self.name: {"name": self.name, "type": "Shadowsocks", "id": "instance"},
            "AI": {"type": "Selector", "all": [self.name], "now": self.name},
        }
        self.publish()

    def publish(self):
        raw = yaml.safe_dump(self.doc, sort_keys=False)
        self.digest = util.sha256_text(raw)
        self.path.write_text(raw)
        index = usage_meter.published_index(self.nodes, self.doc["proxy-groups"], self.digest)
        self.store.update(lambda s: s.update(profile_hash=self.digest, usage_index=index))
        self.store.save_source_cache("one", {"nodes": [sources.node_to_dict(self.node)]})

    def change(self):
        self.node.proxy["password"] = "opaque-replacement"
        verge.mark_profile(self.cfg, self.doc, self.digest)
        self.publish()
        marker = self.doc["proxy-groups"][-1]["name"]
        self.runtime[marker] = {"name": marker, "type": "Selector", "all": ["REJECT"], "now": "REJECT"}
        return marker

    def registry(self, current="A"):
        item = {"type": "remote", "name": "本机聚合", "file": "A.yaml", "url": self.setup._url(), "uid": "A"}
        (self.root / "profiles.yaml").write_text(yaml.safe_dump({"current": current, "items": [item]}))
        (self.root / "profiles").mkdir(exist_ok=True)
        (self.root / "profiles/A.yaml").write_bytes(self.path.read_bytes())

    def test_marker_is_conditional_persistent_and_deterministic(self):
        original = copy.deepcopy(self.doc)
        for digest in (None, self.digest):
            verge.mark_profile(self.cfg, self.doc, digest)
            self.assertEqual(self.doc, original)
        more = copy.deepcopy(original)
        more["proxies"].append({**self.node.proxy, "name": "New"})
        verge.mark_profile(self.cfg, more, self.digest)
        self.assertEqual(more["proxy-groups"], original["proxy-groups"])
        marker = self.change()
        self.assertRegex(marker, r"^SignalLoft-[a-f0-9]{32}$")
        self.assertNotIn("opaque", marker)
        self.assertTrue(self.doc["proxy-groups"][-1]["hidden"])
        repeated = copy.deepcopy(self.doc)
        repeated["proxy-groups"].pop()
        verge.mark_profile(self.cfg, repeated, self.digest)
        self.assertEqual(repeated, self.doc)
        self.path.write_text("corrupt")
        verge.mark_profile(self.cfg, original, self.digest)
        self.assertNotEqual(original["proxy-groups"][-1]["name"], marker)
        self.assertTrue(original["proxy-groups"][-1]["hidden"])

    def test_protocol_aliases_and_missing_or_conflicting_evidence(self):
        for source, runtime in [("ss", "Shadowsocks"), ("ssr", "ShadowsocksR"), ("socks5", "Socks5"),
                                ("http", "Http"), ("hysteria2", "Hysteria2"), ("wireguard", "WireGuard")]:
            self.node.proxy["type"] = source
            self.runtime[self.name]["type"] = runtime
            self.assertEqual(verge.runtime_evidence(self.doc, self.runtime), "matched")
        for bad in [{}, {"type": "ss"}, {"name": "wrong", "type": "WireGuard"}]:
            self.assertFalse(verge.runtime_evidence(self.doc, {**self.runtime, self.name: bad}))
        for bad in [{}, {"all": ["other"]}, {"all": [self.name], "now": "other"},
                    {"all": [self.name], "type": "URLTest"}]:
            self.assertFalse(verge.runtime_evidence(self.doc, {**self.runtime, "AI": bad}))

    @patch("signalloft.clash_api.request")
    def test_status_distinguishes_structure_version_and_switch_during_lookup(self, get):
        self.registry()
        get.return_value = {"proxies": self.runtime}
        self.assertEqual(self.setup.action("status", {})["stage"], "matched")
        marker = self.change()
        self.registry()
        witness = self.runtime.pop(marker)
        self.assertEqual(self.setup.action("status", {})["stage"], "current")
        self.runtime[marker] = witness
        self.assertEqual(self.setup.action("status", {})["stage"], "active")

        def switch(*args, **kwargs):
            self.registry("B")
            return {"proxies": self.runtime}

        get.side_effect = switch
        self.assertNotEqual(self.setup.action("status", {})["stage"], "active")

    @patch("signalloft.clash_api.request")
    def test_unconfirmed_version_not_used_for_dashboard_ip_or_monitor(self, get):
        marker = self.change()
        witness = self.runtime.pop(marker)
        get.return_value = {"proxies": self.runtime}
        report = network.snapshot(self.cfg, self.store, include_system=False)
        self.assertTrue(report["connected"])
        self.assertFalse(report["nodes"][0]["loaded"])
        self.assertFalse(report["groups"][0]["target"])
        ref = report["nodes"][0]["node_ref"]
        with self.assertRaises(ip_probe.ProbeError):
            ip_probe.resolve(self.cfg, ref)
        self.assertNotEqual(monitor.resolve_node(self.cfg, self.store)[1], "clash-api")
        self.runtime[marker] = witness
        self.assertEqual(ip_probe.resolve(self.cfg, ref), self.node.proxy)
        self.assertEqual(monitor.resolve_node(self.cfg, self.store)[1], "clash-api")
        self.node.proxy["server"] = "pending.invalid"
        self.store.save_source_cache("one", {"nodes": [sources.node_to_dict(self.node)]})
        self.assertNotEqual(monitor.resolve_node(self.cfg, self.store)[1], "clash-api")

    @patch("signalloft.clash_api.request")
    def test_google_selection_is_independent_of_ai_and_shared_region(self, get):
        jp = sources.canonicalize_nodes("one", "A", [
            {"name": "日本", "type": "ss", "server": "jp.invalid", "port": 443}
        ])[0][0]
        self.nodes.append(jp)
        self.cfg["clash"]["ai_group"] = "🤖 AI / Google"
        self.cfg["ai"] = {"preferred": {"source": "one", "original": self.node.original_name}}
        self.doc["proxies"].append(jp.proxy)
        self.runtime.pop("AI")
        self.runtime[jp.name] = {"type": "Shadowsocks"}
        self.doc["proxy-groups"] = []
        for name, options in (("🤖 AI", [self.name, jp.name]), ("🇯🇵 日本", [jp.name]),
                              ("🔍 Google", ["🇯🇵 日本", jp.name, self.name])):
            self.doc["proxy-groups"].append({"name": name, "type": "select", "proxies": options})
            self.runtime[name] = {"type": "Selector", "all": options, "now": options[0]}
        self.publish()
        self.store.save_source_cache("one", {"nodes": [sources.node_to_dict(n) for n in self.nodes]})
        get.return_value = {"proxies": self.runtime}
        self.assertEqual(monitor.resolve_node(self.cfg, self.store), (jp, "clash-api"))
        self.runtime["🔍 Google"]["now"] = jp.name
        self.assertEqual(monitor.resolve_node(self.cfg, self.store), (jp, "clash-api"))
        self.runtime["🔍 Google"]["now"] = self.name
        self.runtime["🤖 AI"]["now"] = jp.name
        self.assertEqual(monitor.resolve_node(self.cfg, self.store), (self.node, "clash-api"))
        self.runtime.pop("🔍 Google")
        self.assertNotEqual(monitor.resolve_node(self.cfg, self.store)[1], "clash-api")

    @patch("signalloft.clash_api.request")
    def test_unchanged_node_still_usable_while_an_unrelated_group_is_pending(self, get):
        self.runtime.pop("AI")
        get.return_value = {"proxies": self.runtime}
        report = network.snapshot(self.cfg, self.store, include_system=False)
        self.assertFalse(report["runtime"])
        self.assertFalse(report["groups"][0]["target"])
        self.assertTrue(report["nodes"][0]["loaded"])
        self.assertEqual(ip_probe.resolve(self.cfg, report["nodes"][0]["node_ref"]), self.node.proxy)

    @patch("signalloft.clash_api.request")
    def test_probe_rechecks_marker_without_reparsing_profile(self, get):
        marker = self.change()
        witness = self.runtime[marker]
        before = self.runtime[self.name]
        history = [{"delay": 45, "time": "2026-12-15T10:00:00+08:00"}]
        after = {**before, "extra": {network.TARGETS["latency"]: {"history": history, "alive": True}}}

        def probe(replies):
            get.reset_mock()
            get.side_effect = replies
            with patch("yaml.load", side_effect=AssertionError("probe reparsed YAML")):
                return network.probe(self.cfg, self.name, "latency", store=self.store)["state"]

        self.assertEqual(probe([{**before, "type": "Vless"}]), "unknown")
        self.assertEqual(probe([before, None]), "unknown")
        self.assertEqual(get.call_count, 2)
        self.assertFalse(any("/delay" in call.args[1] for call in get.call_args_list))
        checks = [before, witness, {"delay": 45}, after]
        self.assertEqual(probe(checks + [None]), "unknown")
        self.assertEqual(probe(checks + [witness]), "passed")

    @patch("signalloft.verge.discover", return_value=(Path("/dummy.app"), "2.6"))
    @patch("signalloft.verge.open_config")
    def test_handoff_failures_require_explicit_retry_and_recheck_registry(self, send, discover):
        send.side_effect = [OSError(), subprocess.TimeoutExpired("test", 1), None]
        for body in [{"retry": 1}, {"retry": False}, {"retry": True, "url": "untrusted"}]:
            with self.assertRaises(ValueError):
                self.setup.action("connect", body)
        for body, expected in [({}, "send_failed"), ({"retry": True}, "unconfirmed"), ({"retry": True}, "sent")]:
            result = self.setup.action("connect", body)
            self.assertEqual(result["stage"], expected)
            self.assertNotIn("opaque", json.dumps(result))
            self.assertEqual(bool(self.store.state.get("verge_sent")), expected == "sent")
            restart = verge.Setup(self.cfg, StateStore(self.cfg))
            self.assertEqual(restart.action("connect", {})["stage"], expected)
        self.registry("B")
        self.assertEqual(self.setup.action("connect", {"retry": True})["stage"], "saved")
        self.assertEqual(send.call_count, 3)
