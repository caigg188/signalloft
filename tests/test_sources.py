import unittest

from signalloft import formats, sources


class SourceParsingTest(unittest.TestCase):
    def test_protocol_prefix(self):
        region, extras, mult = sources.parse_name("demo-a", "[vless]美国|标准|A区|x5", "vless")
        self.assertEqual(region, "美国")
        self.assertEqual(extras, ["标准", "A区", "x5"])
        self.assertEqual(mult, 5.0)
        self.assertEqual(sources.canonical_name("demo-a", region, "vless", extras), "demo-a-美国|vless|标准|A区|x5")

    def test_protocol_tag_is_independent_of_source_and_keeps_non_protocol_tags(self):
        for source in ("demo-a", "demo-b"):
            self.assertEqual(sources.parse_name(source, "[VLESS]日本|线路|x2", "vless"), ("日本", ["线路", "x2"], 2))
            self.assertEqual(sources.parse_name(source, "[VIP]日本", "vless")[1], ["[VIP]"])

    def test_flag_name(self):
        region, extras, mult = sources.parse_name("demo-b", "🇺🇸 V美国 02", "vless")
        self.assertEqual(region, "美国")
        self.assertEqual(extras, ["02"])
        self.assertEqual(mult, 1.0)
        self.assertEqual(sources.canonical_name("示例乙", region, "vless", extras), "示例乙-美国|vless|02")

    def test_flag_other_region_no_duplicate(self):
        region, extras, _ = sources.parse_name("demo-b", "🇨🇦 V加拿大", "vless")
        self.assertEqual(region, "加拿大")
        self.assertEqual(extras, [])
        self.assertEqual(sources.canonical_name("示例乙", region, "vless", extras), "示例乙-加拿大|vless")

    def test_multilingual_labels_preserve_identifiers_and_protocol(self):
        for original, region, extras in [
            ("TW-Balancer-01", "台湾", ["TW-Balancer-01"]),
            ("US-Fixed-03", "美国", ["US-Fixed-03"]),
            ("[VLESS]JP-Balancer-01|x2", "日本", ["JP-Balancer-01", "x2"]),
            ("🇰🇭 V柬埔寨", "柬埔寨", []),
            ("🇧🇩 V孟加拉", "孟加拉国", []),
            ("🇲🇰 V马其顿", "北马其顿", []),
            ("🇹🇼 [vless]中國臺灣|家宽|x2", "台湾", ["家宽", "x2"]),
            ("【日本】大阪|x2", "日本", ["大阪", "x2"]),
            ("[香港]-01", "香港", ["01"]),
            ("[vless]🇯🇵 日本|东京|x2", "日本", ["东京", "x2"]),
            ("VN-01", "越南", ["VN-01"]),
            ("Vancouver 1", "加拿大", ["Vancouver 1"]),
            ("VIP-香港 01", "香港", ["VIP-01"]),
            ("VIP-香港-01", "香港", ["VIP-01"]),
            ("[vless]美国|东京|x2", "待确认", ["美国", "东京", "x2"]),
            ("Download-02", "未知", ["Download-02"]),
        ]:
            with self.subTest(original=original):
                result = sources.parse_name("demo", original, "vless")
                self.assertEqual(result, (region, extras, 2 if "x2" in extras else 1))

    def test_override_precedes_conflicts_and_repeated_aliases_are_unique(self):
        original = "🇺🇸日本|x2"
        raw = [{"name": name, "type": "vless"} for name in (original, "台灣", "台湾")]
        nodes, skipped = sources.canonicalize_nodes("demo", "示例", raw, {original: "tw"})
        self.assertEqual(skipped, [])
        self.assertEqual([n.region_group for n in nodes], ["台湾"] * 3)
        self.assertEqual([n.name for n in nodes], ["示例-台湾|vless|日本|x2", "示例-台湾|vless", "示例-台湾|vless-2"])
        self.assertEqual(nodes[0].multiplier, 2)
        self.assertEqual(raw[0]["name"], original)

    def test_legacy_flag_residue_is_removed_without_renumbering_selected_duplicates(self):
        raw = [{"name": name, "type": "vless"} for name in ["香港", "香港", "🇮🇳 V印度", "🇷🇴 V罗马尼亚"]]
        nodes, _ = sources.canonicalize_nodes("demo", "示例", raw)
        selected = nodes[1:]
        expected = [n.name for n in selected]
        for n in selected[1:]:
            n.name = n.proxy["name"] = n.name + "|" + n.original_name[:2] + " V"
        self.assertTrue(sources.relabel_cached(selected, None))
        self.assertEqual([n.name for n in selected], expected)
        self.assertEqual([n.proxy["name"] for n in selected], expected)
        self.assertFalse(sources.relabel_cached(selected, None))

    def test_extract_proxies_ignores_huge_rules(self):
        text = "rules:\n- DOMAIN,a.com,DIRECT\n- DOMAIN,b.com,DIRECT\nproxies:\n- name: one\n  type: http\n  server: node.example.org\n  port: 80\nproxy-groups:\n- name: g\n"
        _, proxies, _ = formats.parse(text)
        self.assertEqual(len(proxies), 1)
        self.assertEqual(proxies[0]["name"], "one")

    def test_extract_proxies_inline(self):
        _, proxies, skips = formats.parse("proxies: [{name: a, type: http, server: node.example.org, port: 80}]\n")
        self.assertEqual((proxies[0]["name"], skips), ("a", []))

    def test_explicit_multiplier_labels(self):
        for name, expected in [("美国 02 x2", 2), ("日本|2x", 2), ("日本 5×", 5), ("香港|1.5倍", 1.5),
                               ("倍率：３", 3), ("日本|x1|3×", 3), ("日本|x0", 0), ("日本 ×0.5", 0.5)]:
            self.assertEqual(sources.advertised_multiplier(name), expected)
            self.assertEqual(sources.parse_name("demo-a", name, "vless")[2], expected)
        for name in ["LAX-02", "JP-02", "日本 10Gbps", "X100Mbps", "1920x1080", "1.2.3.4x", "VIP2X"]:
            self.assertIsNone(sources.advertised_multiplier(name))

    def test_userinfo(self):
        h = {"Subscription-Userinfo": "upload=10; download=20; total=100; expire=123"}
        self.assertEqual(sources.parse_userinfo(h), {"upload": 10, "download": 20, "total": 100, "expire": 123})

    def test_collision_suffix(self):
        raw = [
            {"name": "[vless]美国|标准|x1", "type": "vless"},
            {"name": "[vless]美国|标准|x1", "type": "vless"},
        ]
        nodes, skipped = sources.canonicalize_nodes("demo-a", "demo-a", raw)
        self.assertEqual([n.name for n in nodes], ["demo-a-美国|vless|标准|x1", "demo-a-美国|vless|标准|x1-2"])
        self.assertEqual(skipped, [])

    def test_unknown_region(self):
        region, _, _ = sources.parse_name("demo-b", "🇽🇽 V火星 01", "vless")
        self.assertEqual(region, "未知")


if __name__ == "__main__":
    unittest.main()
