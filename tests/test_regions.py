import re
import unittest
from pathlib import Path
from xml.etree import ElementTree

from signalloft import sources
from signalloft.regions import NAMES, display_region, region_info

ICONS = Path(__file__).resolve().parents[1] / "web/icons"


class DisplayRegionsTest(unittest.TestCase):
    def test_complete_region_catalog(self):
        self.assertEqual(set(NAMES), {path.stem for path in (ICONS / "flags").glob("*.svg")})
        for code, names in NAMES.items():
            flag = "".join(chr(ord(c) + 127397) for c in code)
            for name in [flag, *names, f"{flag} V{names[0]} 01"]:
                with self.subTest(name=name):
                    expected = {"region": names[0], "country": code}
                    self.assertEqual(display_region(name), expected)
                    nodes, skipped = sources.canonicalize_nodes("demo", "示例", [{"name": name, "type": "ss"}])
                    self.assertEqual(skipped, [])
                    node = nodes[0]
                    self.assertEqual(region_info(node.region), expected)
                    self.assertEqual(node.region_group, names[0] if code in {"HK", "TW", "JP", "US", "SG"} else "其他")
                    self.assertTrue(node.name.startswith(f"示例-{names[0]}|ss"))
                    self.assertEqual(node.name, node.proxy["name"])

    def test_proxy_labels(self):
        for code, names in {
            "HK": ["HK01", "hk-iepl-01", "HKG-2", "Hong_Kong", "中国香港", "香港 500GB | WS | CN2"],
            "SG": ["SGP-01", "🇸🇬新加坡 NF|YT|AI", "Singapore 03", "ＳＧ＿０１"],
            "TW": ["中国台湾", "臺北 03", "台灣", "TPE_1", "中國臺灣", "TW-Balancer-01", "[tw] 家宽"],
            "US": ["🇺🇸 V美国 02", "美西01", "LAX-5", "Los Angeles", "US 1 | CF | SS | UDP",
                   "US-Fixed-01", "us-Balancer-01", "USA_01", "ＵＳ－０１", "United–States", "[anytls]us-fixed-01"],
            "GB": ["UK-02", "🇬🇧 倫敦", "GB-1"],
            "JP": ["🇯🇵 大阪", "東京-02", "[vless]Tokyo|x5", "NRT02", "JP-Balancer-01", "jp01", "TYO.02"],
            "KR": ["首爾", "ICN-02"],
            "DE": ["DE 01", "Frankfurt"],
            "ID": ["印度尼西亚"],
            "MO": ["澳門", "Macao"],
            "AE": ["阿联酋", "Dubai"],
            "MK": ["🇲🇰 V马其顿", "馬其頓"],
            "KH": ["🇰🇭 V柬埔寨", "KH_01"],
            "BD": ["🇧🇩 V孟加拉"],
        }.items():
            for name in names:
                self.assertEqual(display_region(name)["country"], code, name)

    def test_conflicts_and_unrelated_labels(self):
        for name in ["香港→美国", "🇭🇰日本中转", "HK ↔ jp", "🇺🇸🇨🇦", "US → IN 01", "东京 Singapore",
                     "[vless]日本|美国|x2", "🇹🇼JP-Balancer-01", "UK 中轉 US", "JP-SG"]:
            self.assertEqual(display_region(name), {"country": "", "region": "待确认"}, name)
        for name in ["", "🇽🇽", "高速专线", "剩余 99 GB", "1.5x", "SS|WS|HY2|CN2|TG|NF|YT|AI|CF",
                     "This is a test", "contact us", "RUSSELL", "BUSINESS", "Download-02", "VIP 01",
                     "https://clash.invalid", "İndia"]:
            self.assertEqual(display_region(name)["country"], "", name)

    def test_explicit_override_takes_precedence(self):
        name = "🇭🇰 日本"
        for hint in ["Taiwan", "TW", "台湾", "台灣", "🇹🇼", "ＴＷ", "TPE"]:
            self.assertEqual(display_region(name, {name: hint}), {"region": "台湾", "country": "TW"})
        self.assertEqual(display_region(name, {name: "自定义"}), {"region": "自定义", "country": ""})
        self.assertEqual(display_region(name, {name: "../US"})["country"], "")

    def test_svg_files_are_passive_local_images(self):
        for path in ICONS.glob("*/*.svg"):
            svg = path.read_text()
            self.assertIsNone(re.search(r"<!ENTITY|<\?xml-stylesheet|javascript:|@import|url\((?!#)", svg, re.I), path)
            root = ElementTree.fromstring(svg)
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg", path)
            self.assertIn("viewBox", root.attrib, path)
            for element in root.iter():
                self.assertNotIn(element.tag.split("}")[-1],
                                 {"script", "image", "iframe", "a", "foreignObject", "animate", "set"}, path)
                for key, value in element.attrib.items():
                    self.assertFalse(key.lower().startswith("on"), path)
                    if key.endswith("href"):
                        self.assertTrue(value.startswith("#"), path)
