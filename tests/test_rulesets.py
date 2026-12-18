import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from signalloft import build
from signalloft.formats import FormatError
from signalloft.rulesets import BUNDLED, RuleSetManager, fetch_ruleset, validate_ruleset
from signalloft.state import StateStore


class RulesetTest(unittest.TestCase):
    def test_validate_payload(self):
        count, err = validate_ruleset("payload:\n  - DOMAIN-SUFFIX,openai.com\n  - DOMAIN,chatgpt.com\n")
        self.assertEqual(count, 2)
        self.assertEqual(err, "")

    def test_validate_rejects_invalid_structures_without_echoing_payload(self):
        for body in (
            "payload: []", "payload: private", "payload: ['private']", "payload: [{key: private}]",
            "payload: [", "payload: ['DOMAIN,private']\npayload: ['DOMAIN,sample.invalid']",
            "payload: [&rule 'DOMAIN,private', *rule]",
        ):
            with self.subTest(body=body):
                count, err = validate_ruleset(body)
                self.assertEqual(count, 0)
                self.assertTrue(err)
                self.assertNotIn("private", err)

    @mock.patch("urllib.request.build_opener")
    def test_download_size_length_and_encoding(self, opener):
        resp = opener.return_value.open.return_value.__enter__.return_value
        resp.status = 200
        args = ("https://rules.invalid/feed", "http://127.0.0.1:7897")
        resp.headers = {"Content-Length": "5"}
        resp.read.return_value = b"\xef\xbb\xbfok"
        self.assertEqual(fetch_ruleset(*args, max_bytes=5), "ok")
        resp.read.assert_called_once_with(6)
        for data, headers in (
            (b"abcdef", {}), (b"short", {"Content-Length": "6"}), (b"\xff", {}),
            (b"ok", {"Content-Length": "bad"}),
        ):
            resp.read.return_value, resp.headers = data, headers
            with self.subTest(data=data), self.assertRaises(FormatError):
                fetch_ruleset(*args, max_bytes=5)
        with self.assertRaises(FormatError):
            fetch_ruleset(args[0], "")

    @mock.patch("signalloft.build.subprocess.run")
    def test_mihomo_classical_warning_before_output_tail(self, run):
        warning = 'level=warning msg="parse classical rule [INVALID,private] error: unsupported rule type"'
        run.return_value = mock.Mock(returncode=0, stdout=warning + "\n" + "x" * 3000, stderr="")
        self.assertEqual(build.validate_profile_text("{}", sys.executable), (False, "invalid classical rule"))

    @unittest.skipUnless(os.environ.get("SIGNALLOFT_TEST_BUNDLED_CORE"), "requires bundled Mihomo")
    def test_bundled_core_classical_payloads(self):
        clash = {"binary": "/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo"}
        for name, path in BUNDLED.items():
            with self.subTest(name=name):
                self.assertGreater(validate_ruleset(path.read_text(encoding="utf-8"), clash)[0], 0)
        mixed = "payload:\n  - DOMAIN,test.invalid\n  - IP-CIDR,invalid\n"
        self.assertEqual(validate_ruleset(mixed, clash)[0], 0)

    def test_manager_fetches_and_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = {
                "fetch_proxy": "http://127.0.0.1:1",
                "clash": {"binary": "local-core", "data_dir": str(root)},
                "paths": {"state_dir": str(root)},
                "rulesets": [{"name": "ai-openai", "url": "http://example.invalid/r", "interval_hours": 24}],
            }
            store = StateStore(cfg)
            mgr = RuleSetManager(cfg, store)
            original = "payload:\n  - DOMAIN-SUFFIX,openai.com\n"
            with (
                mock.patch("signalloft.rulesets.fetch_ruleset", return_value=original),
                mock.patch.object(build, "validate_profile_text", return_value=(True, "")) as validate,
            ):
                res = mgr.refresh(force=True)
            text, binary, data_dir = validate.call_args.args
            self.assertEqual((binary, data_dir), ("local-core", str(root)))
            profile = yaml.safe_load(text)
            self.assertEqual(profile["rules"], ["RULE-SET,candidate,DIRECT", "MATCH,DIRECT"])
            self.assertEqual(profile["rule-providers"]["candidate"], {
                "type": "inline", "behavior": "classical", "payload": ["DOMAIN-SUFFIX,openai.com"],
            })
            self.assertTrue(res["ok"])
            previous = store.state["rulesets"]["ai-openai"]
            self.assertEqual(previous["count"], 1)
            path = root / "rulesets" / "ai-openai.yaml"
            self.assertEqual(path.read_text(), original)
            for failure in ("payload:\n  - INVALID,private", RuntimeError("private")):
                with (
                    mock.patch("signalloft.rulesets.fetch_ruleset", side_effect=[failure]),
                    mock.patch.object(build, "validate_profile_text", return_value=(False, "private")),
                ):
                    result = mgr.refresh(force=True)
                current = store.state["rulesets"]["ai-openai"]
                self.assertFalse(current["ok"])
                self.assertTrue(current["stale"])
                self.assertNotIn("private", str(result))
                self.assertNotIn("private", current["error"])
                for key in ("count", "sha256", "last_success_at"):
                    self.assertEqual(current[key], previous[key])
                self.assertEqual(path.read_text(), original)


if __name__ == "__main__":
    unittest.main()
