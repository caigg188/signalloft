import tempfile
import unittest
from pathlib import Path

import yaml

from signalloft.config import load_sources


class SourcesDirTest(unittest.TestCase):
    def test_load_sources_merges_files_and_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "sources.d").mkdir()
            (d / "sources.d" / "newair.yaml").write_text(yaml.safe_dump({
                "id": "newair", "label": "新机场", "url": "http://example.invalid/sub",
                "refresh_hours": 6, "fetch_order": ["proxy", "direct"],
            }), encoding="utf-8")
            cfg = {
                "refresh_hours": 6,
                "sources": [{"id": "demo-b", "label": "示例乙", "url": "http://example.invalid/demo-b"}],
                "paths": {"state_dir": str(d), "sources_dir": str(d / "sources.d")},
            }
            got = load_sources(cfg)
            self.assertEqual([s["id"] for s in got], ["demo-b", "newair"])
            self.assertEqual(got[1]["fetch_order"], ["proxy", "direct"])

    def test_config_source_wins_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "sources.d").mkdir()
            (d / "sources.d" / "demo-b.yaml").write_text(yaml.safe_dump({
                "id": "demo-b", "label": "重复", "url": "http://example.invalid/dup",
            }), encoding="utf-8")
            cfg = {
                "refresh_hours": 6,
                "sources": [{"id": "demo-b", "label": "示例乙", "url": "http://example.invalid/demo-b"}],
                "paths": {"state_dir": str(d), "sources_dir": str(d / "sources.d")},
            }
            got = load_sources(cfg)
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]["label"], "示例乙")


if __name__ == "__main__":
    unittest.main()
