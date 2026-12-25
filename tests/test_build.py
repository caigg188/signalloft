import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import yaml

from signalloft import build, geosite, sources, util
from signalloft.formats import FormatError

ROOT = Path(__file__).resolve().parent.parent


def make_node(name, source_id="demo-a", label="demo-a", region="美国", extra="标准|x1", original=None):
    raw_name = original or (f"[vless]{region}|{extra}" if source_id == "demo-a" else f"🇺🇸 V{region} 01")
    raw = {"name": raw_name, "type": "vless", "server": "127.0.0.1", "port": 1, "uuid": "00000000-0000-0000-0000-000000000000"}
    nodes, _ = sources.canonicalize_nodes(source_id, label, [raw])
    return nodes[0]


class ValidationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.clash = {"binary": str(self.root / "MacOS/core"), "data_dir": str(self.root)}
        self.bundle = self.root / "Resources/resources/geosite.dat"
        self.bundle.parent.mkdir(parents=True)
        (self.root / "geosite.dat").write_bytes(b"installed")
        self.profile = {
            "rules": ["GEOSITE,category-stun,Proxy", "GEOSITE,category-stun,REJECT", "MATCH,Proxy"],
            "dns": {"nameserver-policy": {"geosite:category-stun,google": ["remote"], "geosite:cn": ["local"]}},
        }

    def test_only_serve_exact_revalidated_bytes_after_replacing_missing_category(self):
        def field(number, data):
            return bytes([number * 8 + 2, len(data)]) + data

        records = b"".join(field(2, bytes([8, i]) + field(2, b"d.invalid")) for i in range(4))
        self.bundle.write_bytes(field(1, field(1, b"CATEGORY-STUN") + records))
        first = (False, "list category-stun not found in geosite.dat")
        with patch.object(build, "validate_profile_text", side_effect=[first, (True, "")]) as validate:
            text = build.validated_text(self.profile, self.root / "current.yaml", None, self.clash, [])
        self.assertEqual(text, validate.call_args.args[0])
        self.assertEqual(validate.call_args.args[2], self.clash["data_dir"])
        doc = yaml.safe_load(text)
        self.assertEqual(doc["rule-providers"]["signalloft-category-stun"], {
            "type": "inline", "behavior": "classical",
            "payload": [s + ",d.invalid" for s in ("DOMAIN-KEYWORD", "DOMAIN-REGEX", "DOMAIN-SUFFIX", "DOMAIN")],
        })
        self.assertEqual(doc["rules"], [
            "RULE-SET,signalloft-category-stun,Proxy", "RULE-SET,signalloft-category-stun,REJECT", "MATCH,Proxy",
        ])
        self.assertEqual(list(doc["dns"]["nameserver-policy"].items()), [
            ("rule-set:signalloft-category-stun", ["remote"]), ("geosite:google", ["remote"]), ("geosite:cn", ["local"]),
        ])

    def test_unsupported_or_unavailable_bundle_never_removes_a_rule(self):
        before = build.dump_profile(self.profile)
        for data in (b"", b"\n\x82", b"\n\x03\x0a\xff", b"\n\x13\n\rCATEGORY-STUN\x12\x02\x08\x05"):
            self.bundle.write_bytes(data)
            self.assertFalse(geosite.inline_category(self.profile, self.clash, "category-stun"))
        self.bundle.unlink()
        with patch.object(build, "validate_profile_text", return_value=(False, "list category-stun not found in geosite.dat")):
            with self.assertRaisesRegex(FormatError, "GeoSite 缺少 category-stun"):
                build.validated_text(self.profile, self.root / "current.yaml", None, self.clash, [])
        self.assertEqual(before, build.dump_profile(self.profile))

    def test_private_core_output_is_classified_and_not_forwarded(self):
        for detail, expected in [
            ("missing binary", "未找到 Mihomo"), ("timeout", "超时"), ("permission denied", "权限"),
            ("missing geosite.dat", "GeoSite"), ("cannot load MMDB", "GeoIP"),
            ("list secret-id not found in geosite.dat", "GeoSite"),
            ("level=info msg=GeoSite\nlevel=error msg=rules[17] secret-id", "第 18 条"),
            ('level=error msg="proxy 0: secret-id invalid REALITY public key"', "Reality"),
            ("unexpected error https://secret-id.invalid/", "Mihomo"),
        ]:
            with self.subTest(detail=detail):
                error = build._validation_error(detail, [make_node("x")])
                self.assertIn(expected, str(error))
                self.assertNotIn("secret-id", str(error))

    def test_only_the_failing_geosite_rule_can_trigger_a_substitution(self):
        missing = "list category-stun not found in geosite.dat"
        wrong_rule = f"rules[10] [GEOSITE,google,Proxy] error: {missing}"
        self.assertIsNone(geosite.missing_category(wrong_rule))
        log = f'level=info msg="{missing}"\nlevel=error msg="proxy 0: unknown method: {missing}"'
        with patch.object(build, "validate_profile_text", return_value=(False, log)), \
                patch.object(geosite, "inline_category", return_value=False) as substitute:
            with self.assertRaises(build.InvalidNode):
                build.validated_text(self.profile, self.root / "current.yaml", None, self.clash, [make_node("x")])
            substitute.assert_not_called()


class EmitterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "current.yaml"
        self.profile = {"name": "🧭 香港", "id": "00123", "flags": [True, 1, "ON"], "rules": ["a", "b"]}
        self.legacy = build.dump_profile(self.profile, legacy=True)

    def candidates(self, digest=None):
        return build.profile_candidates(self.profile, self.path, digest)

    @unittest.skipUnless(hasattr(yaml, "CSafeDumper"), "requires LibYAML")
    def test_fast_path_is_lazy_and_size_limit_counts_utf8_bytes(self):
        with patch("yaml.dump", wraps=yaml.dump) as dump:
            fast = next(self.candidates())
        dump.assert_called_once()
        self.assertIs(dump.call_args.kwargs["Dumper"], yaml.CSafeDumper)
        self.assertEqual(yaml.safe_load(fast), self.profile)
        # Exercise both sides of the boundary even if a later LibYAML changes emoji escaping.
        size = len(self.legacy.encode())
        with patch.object(build, "dump_profile", side_effect=[self.legacy + "\n", self.legacy] * 2):
            with patch.object(build, "MAX_PROFILE_BYTES", size):
                self.assertEqual(list(self.candidates()), [self.legacy])
            with patch.object(build, "MAX_PROFILE_BYTES", size - 1), self.assertRaisesRegex(FormatError, "4 MiB"):
                next(self.candidates())

    def test_missing_dumper_or_serialization_failure_uses_original_emitter(self):
        with patch.object(yaml, "CSafeDumper", None, create=True):
            self.assertEqual(list(self.candidates()), [self.legacy])
        with (
            patch.object(build, "dump_profile", side_effect=[yaml.YAMLError("private"), self.legacy]),
            patch.object(yaml, "CSafeDumper", object(), create=True),
        ):
            self.assertEqual(list(self.candidates()), [self.legacy])

    def test_reject_type_change_reordering_and_malformed_yaml(self):
        for doc in (
            {**self.profile, "flags": [1, True, "ON"]},
            dict(reversed(self.profile.items())),
            {**self.profile, "rules": ["b", "a"]},
            {**self.profile, "id": 123},
            None,
        ):
            text = build.dump_profile(doc, legacy=True) if doc else "rules: ["
            with (
                self.subTest(doc=doc),
                patch.object(yaml, "CSafeDumper", object(), create=True),
                patch.object(build, "dump_profile", side_effect=[text, self.legacy]),
            ):
                self.assertEqual(list(self.candidates()), [self.legacy])

    def test_only_verified_unchanged_bytes_are_reused(self):
        saved = "# original\n" + self.legacy
        digest = util.sha256_text(saved)
        self.path.write_text(saved)
        with patch.object(build, "dump_profile", side_effect=AssertionError("unnecessary dump")):
            self.assertEqual(next(self.candidates(digest)), saved)
        self.assertNotIn(saved, list(self.candidates("0" * 64)))
        self.profile["id"] = "123"
        self.assertNotIn(saved, list(self.candidates(digest)))
        self.path.unlink()
        self.assertEqual(yaml.safe_load(next(self.candidates(digest))), self.profile)

    def test_duplicate_candidates_only_run_validation_once(self):
        self.path.write_text(self.legacy)
        with patch.object(build, "dump_profile", return_value=self.legacy):
            self.assertEqual(list(self.candidates(util.sha256_text(self.legacy))), [self.legacy])


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.rules = build.load_rules(ROOT / "rules.yaml")
        self.base = build.load_base(ROOT / "base.yaml")

    def test_default_groups_and_stable_manual_order(self):
        regions = ["🇭🇰 香港", "🇹🇼 台湾", "🇸🇬 新加坡", "🇺🇸 美国", "🇯🇵 日本", "🌍 其他地区"]
        hk = [make_node("x", label=label, region="香港", extra=extra) for label, extra in (
            ("B", "x0.5"), ("A", "01|x1"), ("A", "02|x1"), ("B", "x1"), ("A", "x2"),
        )]
        rest = [make_node("x", region=r) for r in ("台湾", "新加坡", "美国", "日本", "德国")]
        ordered = [*hk, *rest]
        nodes = list(reversed(ordered))
        profile, meta = build.build_profile(nodes, self.rules, self.base, None)
        groups = {g["name"]: g for g in profile["proxy-groups"]}
        self.assertEqual([p["name"] for p in profile["proxies"]], [n.name for n in nodes])
        self.assertEqual((len(groups), sum(not g.get("hidden") for g in groups.values())), (21, 15))
        self.assertFalse(any("include" in g for g in groups.values()))
        self.assertEqual(groups["🚀 节点选择"]["proxies"], [
            "⚡ 自动选择", "🛟 故障转移", *regions, "DIRECT", *(n.name for n in ordered),
        ])
        self.assertEqual(groups["🛟 故障转移"]["proxies"],
                         ["🇭🇰 香港", "🇯🇵 日本", "🇺🇸 美国", "🇸🇬 新加坡", "🇹🇼 台湾", "🌍 其他地区"])
        for region, pool in zip(regions, [hk, *([n] for n in rest)]):
            with self.subTest(region=region):
                key = f"⚡ {pool[0].region_group}自动选择"
                self.assertEqual(groups[region]["type"], "select")
                self.assertEqual(groups[region]["proxies"], [key, *(n.name for n in pool)])
                self.assertEqual(groups[key], {
                    **groups["⚡ 自动选择"], "name": key, "hidden": True,
                    "proxies": [n.name for n in pool if n.multiplier <= 1],
                })
        self.assertEqual(groups["⚡ 自动选择"]["type"], "url-test")
        self.assertTrue(groups["⚡ 自动选择"]["lazy"])
        self.assertEqual(meta["ai_members"], [
            "🚀 节点选择", "⚡ 自动选择", "⚡ 美国自动选择", "🇺🇸 美国",
            "🇸🇬 新加坡", "🇯🇵 日本", "🇹🇼 台湾", rest[2].name,
        ])
        self.assertEqual(groups["🤖 AI"]["default-selected"], "⚡ 美国自动选择")
        self.assertEqual(groups["🔍 Google"]["proxies"], [
            rest[2].name, rest[3].name, rest[1].name,
        ])
        self.assertNotIn("default-selected", groups["🔍 Google"])
        scene = ["🚀 节点选择", "⚡ 自动选择", *regions]
        for name in ("📱 通讯 / 社交", "🎬 流媒体", "💻 开发 / 技术"):
            self.assertEqual(groups[name]["proxies"], scene)
        self.assertEqual(groups["🍎 Apple"]["proxies"], ["DIRECT", *scene])

    def test_regional_limit_has_no_cross_region_or_paid_fallback(self):
        hk = make_node("x", region="香港", extra="x0.5")
        us = make_node("x", region="美国", extra="x1")
        wrapped, _ = sources.canonicalize_nodes("fake", "fake", [
            {"name": f"香港 {kind}", "type": kind} for kind in ("direct", "pass", "compatible")
        ])
        profile, meta = build.build_profile([us, hk, *wrapped], self.rules, self.base, None, 0.5)
        groups = {g["name"]: g["proxies"] for g in profile["proxy-groups"]}
        self.assertEqual(groups["⚡ 自动选择"], [hk.name])
        self.assertEqual(groups["⚡ 香港自动选择"], [hk.name])
        self.assertEqual(groups["🇺🇸 美国"], [us.name])
        self.assertNotIn("⚡ 美国自动选择", groups)
        self.assertEqual(groups["🛟 故障转移"], ["🇭🇰 香港"])
        self.assertEqual(groups["🤖 AI"], meta["ai_members"])
        self.assertEqual(meta["ai_members"][0], "🚀 节点选择")
        ai = next(g for g in profile["proxy-groups"] if g["name"] == "🤖 AI")
        self.assertNotIn("default-selected", ai)
        google = next(g for g in profile["proxy-groups"] if g["name"] == "🔍 Google")
        self.assertNotIn("default-selected", google)
        self.assertEqual(google["proxies"], [us.name])
        self.assertIn(us.name, groups["🚀 节点选择"])
        self.assertNotIn("🇯🇵 日本", groups)
        self.assertNotIn("⚡ 日本自动选择", groups)
        self.assertNotIn("🇯🇵 日本", groups["🚀 节点选择"])

    def test_groups_and_ai_preferred(self):
        nodes = [
            make_node("x", "demo-a", "demo-a", "美国", "标准|A区|x5"),
            make_node("y", "demo-b", "示例乙", "美国", "02", original="🇺🇸 V美国 02"),
            make_node("z", "demo-a", "demo-a", "香港", "标准|x1"),
            make_node("a", "demo-b", "示例乙", original="🇺🇸 V美国 01"),
            make_node("b", "demo-b", "示例乙", original="🇺🇸 V美国 03"),
            make_node("sg", region="新加坡"),
        ]
        profile, meta = build.build_profile(nodes, self.rules, self.base, {"source": "demo-b", "original": "🇺🇸 V美国 02"}, 1)
        groups = {g["name"]: g for g in profile["proxy-groups"]}
        ai = groups["🤖 AI"]
        self.assertEqual(ai["default-selected"], nodes[1].name)
        self.assertEqual(ai["proxies"], [
            "🚀 节点选择", "⚡ 自动选择", "⚡ 美国自动选择", "🇺🇸 美国", "🇸🇬 新加坡",
            nodes[3].name, nodes[1].name, nodes[4].name, nodes[0].name,
        ])
        self.assertEqual(meta["ai_members"], ai["proxies"])
        self.assertNotIn("default-selected", groups["🔍 Google"])
        self.assertEqual(groups["🔍 Google"]["proxies"], [
            nodes[3].name, nodes[1].name, nodes[4].name, nodes[0].name, nodes[5].name,
        ])
        self.assertNotIn("demo-a-美国|vless|标准|A区|x5", groups["⚡ 自动选择"]["proxies"])
        self.assertIn("demo-a-美国|vless|标准|A区|x5", groups["🇺🇸 美国"]["proxies"])
        self.assertNotIn("mixed-port", profile)
        self.assertEqual(profile["rules"][-1], "MATCH,🚀 节点选择")

    def test_no_us_falls_back_to_select(self):
        nodes = [make_node("x", region=r) for r in ("香港", "台湾", "日本")]
        missing = {"source": "demo-b", "original": "🇺🇸 V美国 02"}
        profile, _ = build.build_profile(nodes, self.rules, self.base, missing, 1)
        groups = {g["name"]: g for g in profile["proxy-groups"]}
        ai = groups["🤖 AI"]
        self.assertNotIn("default-selected", ai)
        self.assertEqual(ai["proxies"], ["🚀 节点选择", "⚡ 自动选择", "🇯🇵 日本", "🇹🇼 台湾"])
        self.assertNotIn("default-selected", groups["🔍 Google"])
        self.assertEqual(groups["🔍 Google"]["proxies"], [nodes[2].name])

    def test_google_fixed_nodes_follow_region_order_even_with_paid_and_missing_regions(self):
        nodes = [make_node("x", region=region, extra=extra)
                 for region in ("台湾", "新加坡", "日本", "香港", "美国", "德国")
                 for extra in ("03|x5", "02|x1", "01|x1")]
        profile, _ = build.build_profile(nodes, self.rules, self.base, None)
        groups = {g["name"]: g for g in profile["proxy-groups"]}
        google = groups["🔍 Google"]
        self.assertEqual(google["type"], "select")
        fixed = [name for region in ("🇺🇸 美国", "🇯🇵 日本", "🇸🇬 新加坡")
                 for name in groups[region]["proxies"][1:]]
        self.assertEqual(google["proxies"], fixed)
        self.assertEqual(len(fixed), 9)
        self.assertNotIn(groups["🇹🇼 台湾"]["proxies"][1], google["proxies"])
        self.assertNotIn("🤖 AI / Google", groups)

    def test_google_auto_uses_only_healthy_eligible_nodes_from_each_region(self):
        us_ok = make_node("x", region="美国", extra="01|x1")
        us_bad = make_node("x", region="美国", extra="02|x1")
        us_paid = make_node("x", region="美国", extra="03|x5")
        jp = make_node("x", region="日本", extra="01|x1")
        sg_ok = make_node("x", region="新加坡", extra="01|x1")
        nodes = [us_ok, us_bad, us_paid, jp, sg_ok]
        google_auto = {
            "美国": [us_ok.name, us_paid.name],
            "日本": [],
            "新加坡": [sg_ok.name],
        }
        profile, _ = build.build_profile(nodes, self.rules, self.base, None, 1, google_auto=google_auto)
        groups = {g["name"]: g for g in profile["proxy-groups"]}
        self.assertEqual(groups["⚡ Google 美国自动选择"]["proxies"], [us_ok.name])
        self.assertNotIn("⚡ Google 日本自动选择", groups)
        self.assertEqual(groups["⚡ Google 新加坡自动选择"]["proxies"], [sg_ok.name])
        self.assertTrue(groups["⚡ Google 美国自动选择"]["hidden"])
        self.assertEqual(groups["🔍 Google"]["default-selected"], "⚡ Google 美国自动选择")
        manual = [n for region in ("🇺🇸 美国", "🇯🇵 日本", "🇸🇬 新加坡")
                  for n in groups[region]["proxies"][1:]]
        self.assertEqual(groups["🔍 Google"]["proxies"], [
            "⚡ Google 美国自动选择", "⚡ Google 新加坡自动选择", *manual,
        ])
        self.assertNotIn(us_bad.name, groups["⚡ Google 美国自动选择"]["proxies"])
        self.assertNotIn(us_paid.name, groups["⚡ Google 美国自动选择"]["proxies"])

    def test_google_ai_precedes_general_ai_and_youtube_keeps_streaming(self):
        rules = self.rules["rules"]
        china = rules.index("GEOSITE,category-ai-cn,DIRECT")
        first_ai = min(i for i, rule in enumerate(rules) if ",🤖 AI" in rule)
        for rule in ("RULE-SET,ai-gemini,🔍 Google,no-resolve", "GEOSITE,google-gemini,🔍 Google",
                     "GEOSITE,google-deepmind,🔍 Google"):
            self.assertLess(china, rules.index(rule))
            self.assertLess(rules.index(rule), first_ai)
        for provider in ("ai-openai", "ai-claude", "ai-copilot"):
            self.assertIn(f"RULE-SET,{provider},🤖 AI,no-resolve", rules)
        for category in ("category-ai-!cn", "category-ai-chat-!cn", "openai", "anthropic", "github-copilot"):
            self.assertIn(f"GEOSITE,{category},🤖 AI", rules)
        self.assertLess(rules.index("GEOSITE,youtube,🎬 流媒体"), rules.index("GEOSITE,google,🔍 Google"))
        self.assertLess(rules.index("GEOSITE,google,🔍 Google"), rules.index("GEOSITE,cn,DIRECT"))
        self.assertFalse(any("🤖 AI / Google" in rule for rule in rules))

    def test_legacy_ai_template_keeps_saved_us_group(self):
        ai = next(g for g in self.rules["proxy-groups"] if g.get("include") == "ai")
        del ai["proxies"]
        node = make_node("us")
        _, members = build.build_groups([node], self.rules, None)
        self.assertEqual(members, ["🇺🇸 美国", node.name])

    def test_dns_split_and_no_direct_fallback(self):
        direct, _ = sources.canonicalize_nodes("fake", "fake", [{"name": "alias", "type": "direct"}])
        paid = make_node("x", extra="标准|x5")
        profile, _ = build.build_profile([*direct, paid], self.rules, self.base, None)
        doc = yaml.safe_load(build.dump_profile(profile))
        dns = doc["dns"]
        groups = {g["name"]: g for g in doc["proxy-groups"]}
        self.assertEqual(groups["⚡ 自动选择"]["proxies"], [paid.name])
        self.assertNotIn("⚡ 美国自动选择", groups)
        self.assertEqual(groups["🇺🇸 美国"]["proxies"], [paid.name])
        self.assertEqual(groups["🛟 故障转移"]["proxies"], ["🇺🇸 美国"])
        with self.assertRaisesRegex(ValueError, "代理节点"):
            build.build_profile(direct, self.rules, self.base, None)
        self.assertTrue(dns["respect-rules"])
        self.assertFalse(dns["use-system-hosts"])
        self.assertFalse(dns.get("fallback"))
        self.assertNotIn("listen", dns)
        self.assertNotIn("tun", doc)
        for key in ("default-nameserver", "direct-nameserver", "proxy-server-nameserver", "nameserver"):
            self.assertTrue(dns[key])
            for endpoint in dns[key]:
                parsed = urlsplit(endpoint)
                self.assertEqual(parsed.scheme, "https")
                if key == "nameserver":
                    self.assertEqual(parsed.fragment, "⚡ 自动选择")
        policy = dns["nameserver-policy"]
        self.assertEqual(policy["geosite:private"], ["system://"])
        self.assertEqual(policy["geosite:cn"], dns["direct-nameserver"])
        self.assertEqual(policy["geosite:category-ai-cn"], dns["direct-nameserver"])
        self.assertTrue(dns["direct-nameserver-follow-policy"])
        self.assertEqual(list(policy)[-1], "geosite:cn")
        for key in ("geosite:category-stun", "whoami.akamai.net"):
            self.assertEqual(policy[key], dns["nameserver"])
        self.assertFalse(any("stun" in name for name in dns["fake-ip-filter"]))

    def test_privacy_rule_order_and_no_pre_resolution(self):
        rules = self.rules["rules"]
        for rule in rules:
            if rule.startswith(("RULE-SET,", "IP-CIDR", "GEOIP,")):
                self.assertTrue(rule.endswith(",no-resolve"), rule)
        providers = {r.split(",")[1] for r in rules if r.startswith("RULE-SET,")}
        self.assertEqual(providers, set(self.rules["rule-providers"]))
        policy = self.base["dns"]["nameserver-policy"]
        domains = next(k for k in policy if k.startswith("rule-set:"))
        self.assertEqual(set(domains.split(":")[1].split(",")), providers)
        self.assertEqual(policy[domains], self.base["dns"]["nameserver"])
        cn_ai = rules.index("GEOSITE,category-ai-cn,DIRECT")
        for target in ("GEOSITE,category-stun", "DOMAIN,stun.cloudflare.com", "DOMAIN,global.stun.twilio.com"):
            proxy = rules.index(target + ",⚡ 自动选择")
            reject = rules.index(target + ",REJECT")
            self.assertLess(proxy, reject)
            self.assertLess(reject, cn_ai)
        self.assertLess(cn_ai, next(i for i, r in enumerate(rules) if r.startswith("RULE-SET,")))
        self.assertEqual(rules[-3:], ["GEOSITE,cn,DIRECT", "GEOIP,CN,DIRECT,no-resolve", "MATCH,🚀 节点选择"])

    def test_group_references_exist(self):
        nodes = [make_node("x", "demo-a", "demo-a", "香港", "标准|x1"), make_node("y", "demo-b", "示例乙", "日本", "01")]
        profile, _ = build.build_profile(nodes, self.rules, self.base, None, 1)
        names = {n["name"] for n in profile["proxies"]} | {g["name"] for g in profile["proxy-groups"]} | {"DIRECT", "REJECT", "PASS", "COMPATIBLE"}
        for group in profile["proxy-groups"]:
            for proxy in group["proxies"]:
                self.assertIn(proxy, names, f"{group['name']} -> {proxy}")

    def test_validate_with_mihomo(self):
        binary = "/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo"
        if not Path(binary).exists():
            self.skipTest("mihomo not installed")
        nodes = [make_node("x", "demo-a", "demo-a", "香港", "标准|x1")]
        profile, _ = build.build_profile(nodes, self.rules, self.base, None, 1)
        text = build.dump_profile(profile)
        data = Path(binary).parent.parent / "Resources/resources"
        if not all((data / name).is_file() for name in ("geosite.dat", "Country.mmdb", "ASN.mmdb")):
            self.skipTest("bundled offline geodata unavailable")
        ok, detail = build.validate_profile_text(text, binary, str(data))
        self.assertTrue(ok, detail)


if __name__ == "__main__":
    unittest.main()
