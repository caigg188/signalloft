import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from signalloft import build, sources, subscriptions, util
from signalloft.refresh import RefreshManager
from signalloft.state import StateStore

ROOT = Path(__file__).resolve().parent.parent


def body(name):
    return yaml.safe_dump({"proxies": [{"name": name, "type": "vless", "server": "node.example.org", "port": 443, "uuid": "11111111-2222-4333-8444-555555555555"}]}, allow_unicode=True)


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp.name)
        self.cfg = {
            "server": {"host": "127.0.0.1", "port": 0, "sub_token": "s", "ui_token": "u"},
            "sources": [
                {"id": "demo-a", "label": "demo-a", "url": "https://a.example.invalid/sub", "refresh_hours": 6, "fetch_order": ["direct"]},
                {"id": "demo-b", "label": "示例乙", "url": "https://b.example.invalid/sub", "refresh_hours": 6, "fetch_order": ["direct"]},
            ],
            "fetch_proxy": "http://127.0.0.1:1", "refresh_hours": 6,
            "clash": {"api": "http://127.0.0.1:1", "unix_socket": "", "secret": "x", "binary": "/x", "data_dir": "", "ai_group": "🤖 AI / Google"},
            "ai": {"preferred": {"source": "demo-b", "original": "🇺🇸 V美国 02"}, "max_auto_multiplier": 1},
            "tg": {"enabled": False, "env_file": "/x"}, "monitor": {"schedule": "09:00", "stale_hours": 20, "alert_repeat_hours": 24, "retry_delay_seconds": 0},
            "paths": {"rules": str(ROOT / "rules.yaml"), "base": str(ROOT / "base.yaml"), "state_dir": str(self.state_dir), "log": str(self.state_dir / "log"), "profile_name": "本机聚合"},
        }
        self.store = StateStore(self.cfg)
        self.store.replace({"version": 1, "sources": {}, "clash": {}, "check": {}, "alerts": {}, "profile": {}, "last_error": ""})
        for sid, name in [("demo-a", "[vless]香港|标准|x1"), ("demo-b", "🇺🇸 V美国 02")]:
            parsed = subscriptions.parse({"id": sid, "label": sid}, body(name), {})
            self.store.save_source_cache(sid, {"saved_at": util.iso(), "usage": {}, "nodes": [sources.node_to_dict(n) for n in parsed["nodes"]], "raw_count": 1, "skipped": []})
        self.manager = RefreshManager(self.cfg, self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def _published_profile(self):
        for key in ("base", "rules"):
            path = self.state_dir / (key + ".yaml")
            path.write_bytes((ROOT / path.name).read_bytes())
            self.cfg["paths"][key] = str(path)
        state = self.store.state
        state["sources"] = {s["id"]: {"ok": True, "last_attempt_at": util.iso()} for s in self.cfg["sources"]}
        state["rules_mtime"] = (self.state_dir / "rules.yaml").stat().st_mtime_ns
        self.store.replace(state)  # Older installations have no base_mtime yet.
        profile = self.state_dir / "current.yaml"
        profile.write_text("mode: rule\n")
        return profile

    @mock.patch("signalloft.subscriptions.fetch")
    @mock.patch("signalloft.build.validate_profile_text", return_value=(True, "ok"))
    def test_local_changes_reuse_cached_nodes(self, validate, fetch):
        profile = self._published_profile()
        previous = self.store.state["sources"]
        self.assertTrue(self.manager.due())
        self.assertTrue(self.manager.refresh()["ok"])
        self.assertFalse(self.manager.due())
        self.assertTrue(yaml.safe_load(profile.read_text())["dns"]["respect-rules"])
        for key in ("base", "rules"):
            path = self.state_dir / (key + ".yaml")
            stamp = path.stat().st_mtime_ns + 1000000000
            os.utime(path, ns=(stamp, stamp))
            self.assertTrue(self.manager.due())
            self.assertTrue(self.manager.refresh()["ok"])
            self.assertFalse(self.manager.due())
        self.assertEqual(self.store.state["sources"], previous)
        fetch.assert_not_called()

    @mock.patch("signalloft.subscriptions.fetch")
    def test_invalid_or_concurrently_changed_templates_keep_last_profile(self, fetch):
        profile = self._published_profile()
        original = profile.read_bytes()
        base = self.state_dir / "base.yaml"
        base.write_text("dns: [")
        self.assertFalse(self.manager.refresh()["ok"])
        self.assertFalse(self.manager.due())
        self.assertFalse(self.manager.retry_due())
        self.assertEqual(profile.read_bytes(), original)
        base.write_text("mode: rule\n")
        os.utime(base, (123, 123))
        self.assertTrue(self.manager.due())

        def edit_during_validation(*args):
            os.utime(base, (456, 456))
            return True, "ok"

        with mock.patch("signalloft.build.validate_profile_text", side_effect=edit_during_validation):
            self.assertFalse(self.manager.refresh()["ok"])
        self.assertTrue(self.manager.due())
        self.assertEqual(profile.read_bytes(), original)
        fetch.assert_not_called()

    @mock.patch("signalloft.subscriptions.fetch")
    @mock.patch("signalloft.build.validate_profile_text", return_value=(True, "ok"))
    def test_local_domains_only_expand_at_the_template_marker(self, validate, fetch):
        path = self._published_profile()
        self.cfg["local"] = {"proxy_domains": ["feed.example.invalid"]}
        self.assertTrue(self.manager.refresh()["ok"])
        rules = yaml.safe_load(path.read_text())["rules"]
        rule = "DOMAIN,feed.example.invalid,⚡ 自动选择"
        self.assertLess(rules.index("GEOSITE,private,DIRECT"), rules.index(rule))
        self.assertLess(rules.index(rule), rules.index("GEOSITE,category-stun,⚡ 自动选择"))
        rules.remove(rule)
        self.assertEqual(rules, build.load_rules(self.cfg["paths"]["rules"])["rules"])
        fetch.assert_not_called()

    def test_validate_fallback_before_publishing_and_keep_served_hash(self):
        path = self._published_profile()

        def distinct_outputs(profile, *, legacy):
            return ("" if legacy else "# fast\n") + yaml.safe_dump(profile, sort_keys=False)

        self.enterContext(mock.patch.object(yaml, "CSafeDumper", object(), create=True))
        self.enterContext(mock.patch.object(build, "dump_profile", side_effect=distinct_outputs))
        with mock.patch.object(build, "validate_profile_text", side_effect=[(False, "private"), (True, "")]) as check:
            self.assertTrue(self.manager.refresh()["ok"])
        fast, legacy = [call.args[0] for call in check.call_args_list]
        self.assertNotEqual(fast, legacy)
        self.assertEqual(yaml.safe_load(fast), yaml.safe_load(legacy))
        self.assertEqual(path.read_text(), legacy)
        digest = util.sha256_text(legacy)
        self.assertEqual(self.store.state["usage_index"]["hash"], digest)
        self.store.mark_served(digest)
        with mock.patch.object(build, "validate_profile_text", return_value=(True, "")) as check:
            self.assertTrue(self.manager.refresh()["ok"])
        check.assert_called_once()
        self.assertEqual(check.call_args.args[0], legacy)
        self.assertEqual(self.store.state["profile_hash"], self.store.state["clash"]["last_served_hash"])
        with mock.patch.object(build, "validate_profile_text", return_value=(False, "private")) as check:
            result = self.manager.refresh()
        self.assertFalse(result["ok"])
        self.assertNotIn("private", result["error"])
        self.assertEqual(check.call_count, 2)
        self.assertEqual(path.read_text(), legacy)
        self.assertEqual(self.store.state["profile_hash"], digest)
        self.assertEqual(self.store.state["usage_index"]["hash"], digest)

    def test_one_source_failure_uses_cache(self):
        ok = sources.SourceFetch(ok=True, body=body("🇺🇸 V美国 02"), headers={})
        fail = sources.SourceFetch(ok=False, error="HTTP 500")
        with mock.patch("signalloft.subscriptions.fetch", side_effect=[fail, ok]), mock.patch("signalloft.build.validate_profile_text", return_value=(True, "ok")):
            res = self.manager.refresh(force=True)
        self.assertTrue(res["ok"], res)
        st = self.store.state
        self.assertTrue(st["sources"]["demo-a"]["stale"])
        self.assertFalse(st["sources"]["demo-a"]["ok"])
        self.assertTrue(st["sources"]["demo-b"]["ok"])
        self.assertEqual(st["usage_index"]["hash"], st["profile_hash"])
        self.assertEqual(set(st["usage_index"]["owners"].values()), {"demo-a", "demo-b"})
        self.assertTrue((self.state_dir / "current.yaml").exists())

    @mock.patch("signalloft.build.validate_profile_text", return_value=(True, "ok"))
    @mock.patch("signalloft.subscriptions.download")
    def test_legacy_source_uses_checked_parser_and_holds_cache_until_confirmed(self, download, check):
        original = self.store.load_source_cache("demo-a")
        download.return_value = (body("美国") + "- {name: dropped, type: unknown}\n", {})
        for _ in range(2):
            self.assertTrue(self.manager.refresh(only="demo-a")["ok"])
            self.assertTrue(self.store.state["sources"]["demo-a"]["stale"])
            self.assertEqual(self.store.load_source_cache("demo-a"), original)
        download.return_value = (body("美国"), {"Subscription-Userinfo": "expire=1"})
        self.assertTrue(self.manager.refresh(only="demo-a")["ok"])
        self.assertIn("过期", self.store.state["sources"]["demo-a"]["error"])
        download.return_value = ("trojan://abc@other.invalid:443#美国", {})
        self.assertTrue(self.manager.refresh(only="demo-a")["ok"])
        info = self.store.state["sources"]["demo-a"]
        self.assertEqual((info["format"], info["ok"], info["consecutive_failures"]), ("代理 URI", True, 0))

    @mock.patch("signalloft.subscriptions.download")
    def test_only_invalid_source_rolls_back_and_recovery_waits_for_publication(self, download):
        download.side_effect = lambda url, _proxy: (body("日本" if "a.example" in url else "台湾"), {})
        before = self.store.load_source_cache("demo-b")
        self.store.update(lambda s: s["alerts"].update({"demo-b": {"alerted": True}}))

        def check(text, *args):
            if "台湾|vless" in text:
                return False, 'level=error msg="proxy 1: ss secret.invalid:443 cipher: secret unknown method"'
            return True, ""

        with mock.patch.object(build, "validate_profile_text", side_effect=check), mock.patch("signalloft.tg_channel.alert") as alert:
            self.assertTrue(self.manager.refresh(force=True)["ok"])
            alert.assert_not_called()
        info = self.store.state["sources"]
        self.assertTrue(info["demo-a"]["ok"])
        self.assertEqual(info["demo-a"]["regions"], {"日本": 1})
        self.assertTrue(info["demo-b"]["stale"])
        self.assertEqual(info["demo-b"]["consecutive_failures"], 1)
        self.assertNotIn("secret", info["demo-b"]["error"])
        self.assertEqual(self.store.load_source_cache("demo-b"), before)
        previous = (self.state_dir / "current.yaml").read_bytes()
        with mock.patch.object(build, "validate_profile_text", return_value=(False, "private")):
            self.assertFalse(self.manager.refresh(force=True)["ok"])
        self.assertEqual(self.store.state["sources"]["demo-b"]["consecutive_failures"], 2)
        self.assertEqual(previous, (self.state_dir / "current.yaml").read_bytes())

    def _legacy_cached_profile(self):
        path = self._published_profile()
        self.cfg["sources"][0].update(kind="manual", items=[])
        state = self.store.state
        state["base_mtime"] = Path(self.cfg["paths"]["base"]).stat().st_mtime_ns
        state["selections"] = {"demo-a": {"include": ["selected"], "future": False}}
        for sid, original in [("demo-a", "JP-Balancer-01"), ("demo-b", "US-Fixed-03")]:
            cache = self.store.load_source_cache(sid)
            row = cache["nodes"][0]
            name = f"{sid}-未知|vless|{original}"
            row.update(name=name, original_name=original, region="未知", region_group="其他")
            row["proxy"]["name"] = name
            self.store.save_source_cache(sid, cache)
            state["sources"][sid].update(regions={"其他": 1}, nodes=1)
        self.store.replace(state)
        return path

    @mock.patch("signalloft.subscriptions.fetch")
    @mock.patch("signalloft.build.validate_profile_text", return_value=(True, "ok"))
    def test_upgrade_relabels_only_cached_rows_and_preserves_selection(self, validate, fetch):
        path = self._legacy_cached_profile()
        state = self.store.state
        cached = self.store.load_source_cache("demo-a")
        self.assertTrue(self.manager.due())
        self.assertTrue(self.manager.refresh()["ok"])
        self.assertFalse(self.manager.due())
        fetch.assert_not_called()
        after = self.store.state
        self.assertEqual(after["selections"], state["selections"])
        self.assertEqual(after["sources"]["demo-a"], dict(state["sources"]["demo-a"], regions={"日本": 1}))
        self.assertEqual(after["profile"]["regions"], {"日本": 1, "美国": 1})
        saved = self.store.load_source_cache("demo-a")
        self.assertEqual(saved["saved_at"], cached["saved_at"])
        row = saved["nodes"][0]
        self.assertEqual(row["name"], "demo-a-日本|vless|JP-Balancer-01")
        self.assertEqual(row["proxy"], dict(cached["nodes"][0]["proxy"], name=row["name"]))
        self.assertEqual(row["proxy"], yaml.safe_load(path.read_text())["proxies"][0])
        self.assertEqual(after["usage_index"]["owners"][row["name"]], "demo-a")
        before = path.read_bytes()
        with mock.patch.object(self.store, "save_source_cache") as write:
            self.assertTrue(self.manager.refresh()["ok"])
            write.assert_not_called()
        self.assertEqual(path.read_bytes(), before)
        fetch.assert_not_called()

    @mock.patch("signalloft.subscriptions.fetch", return_value=sources.SourceFetch(ok=False))
    def test_failed_upgrade_keeps_old_names_and_retries_from_stale_cache(self, fetch):
        path = self._legacy_cached_profile()
        before = path.read_bytes()
        caches = {sid: self.store.source_cache_path(sid).read_bytes() for sid in ("demo-a", "demo-b")}
        with mock.patch("signalloft.build.validate_profile_text", return_value=(False, "error")):
            self.assertFalse(self.manager.refresh(force=True)["ok"])
        self.assertEqual(path.read_bytes(), before)
        for sid, old in caches.items():
            self.assertEqual(self.store.source_cache_path(sid).read_bytes(), old)
            self.assertEqual(self.store.state["sources"][sid]["regions"], {"其他": 1})
        with mock.patch("signalloft.build.validate_profile_text", return_value=(True, "ok")):
            self.assertTrue(self.manager.refresh()["ok"])
        fetch.assert_called_once()
        stale = self.store.state["sources"]["demo-b"]
        self.assertFalse(stale["ok"])
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["regions"], {"美国": 1})
        self.assertEqual(self.store.load_source_cache("demo-b")["nodes"][0]["name"], "demo-b-美国|vless|US-Fixed-03")


if __name__ == "__main__":
    unittest.main()
