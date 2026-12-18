import contextlib
import gzip
import json
import unittest
from unittest.mock import Mock, patch

from signalloft import ip_probe, ip_services as svc


class PublicEntryTests(unittest.TestCase):
    def state(self, key, status, data="", **headers):
        response = Mock(status=status)
        response.read.return_value = data.encode()
        response.getheader.side_effect = headers.get
        state, path = svc.classify(key, response, svc.TARGETS[key][1])
        if response.read.called:
            response.read.assert_called_once_with(svc.HTML_LIMIT if key in svc.LARGE_PAGES else svc.LIMIT)
        self.assertFalse(path)
        return state

    def test_no_guess_on_status_or_unknown_body(self):
        for code, expected in ((403, "denied"), (429, "limited"), (503, "server"),
                               (404, "unexpected"), (200, "unexpected")):
            self.assertEqual(self.state("gpt", code, "<html>ChatGPT</html>"), expected)
        self.assertEqual(self.state("gpt", 403, **{"cf-mitigated": "challenge"}), "challenge")
        self.assertEqual(self.state("claude", 200, "<html><title>Just a moment...</title>"), "challenge")
        self.assertEqual(self.state("openai", 403, '{"code":"unsupported_country_region_territory"}'), "region")
        self.assertEqual(self.state("google", 403, "unregistered callers"), "auth")
        self.assertEqual(self.state("openai", 401), "auth")
        self.assertEqual(self.state("claude", 307, Location="/login?redirect=secret"), "login")
        self.assertEqual(self.state("gemini", 302, Location="https://accounts.google.com/ServiceLogin"), "login")
        self.assertEqual(self.state("yt", 200, "<html><title>YouTube</title>"), "normal")
        self.assertEqual(self.state("premium", 200, "<html><title>YouTube</title>"), "unexpected")
        self.assertEqual(self.state("gemini", 200, "<html><title>Sign in</title>"), "login")

    def test_late_titles_and_compression_limits(self):
        padding = " " * (900 * 1024)
        page = f"<html><head>{padding}<title>Google Gemini</title></head></html>"
        self.assertEqual(self.state("gemini", 200, page), "normal")
        self.assertEqual(self.state("premium", 200, page.replace("Google Gemini", "YouTube Premium")), "normal")
        for data, expected in ((gzip.compress(page.encode()), "normal"),
                               (gzip.compress(page.encode())[:-8], "unexpected"),
                               (gzip.compress((page + padding).encode()), "unexpected"),
                               (b"invalid", "unexpected")):
            response = Mock(status=200)
            response.getheader.side_effect = {"Content-Encoding": "gzip"}.get
            response.read.return_value = data
            self.assertEqual(svc.classify("gemini", response, "/app")[0], expected)
            response.read.assert_called_once_with(svc.WIRE_LIMIT)
        self.assertEqual(svc._redirect("studio", "/", "/welcome?x=y"), ("redirect", "/welcome"))

    def test_streaming_content_and_path_are_separate_from_access(self):
        self.assertEqual(self.state("netflix", 200, "<html><title>Netflix proxy detected</title>"), "content")
        self.assertEqual(svc._region_hint("spotify", "/intl-jp/"), "JP")
        self.assertIsNone(svc._region_hint("claude", "/us/"))
        self.assertIsNone(svc._region_hint("netflix", "/"))

    def test_directory_requires_model_record(self):
        for key in svc.CATALOGS:
            self.assertEqual(self.state(key, 200, '{"data":[{"id":"sample"}]}'), "directory")
            self.assertEqual(self.state(key, 200, '{"data":[]}'), "unexpected")
            self.assertEqual(self.state(key, 200, '<html><title>Sign in</title>'), "unexpected")

    def test_only_known_same_site_paths_no_parameters(self):
        for url in ("https://example.org/login", "//bad.invalid/a", "https://web.telegram.org:8000/a",
                    "http://web.telegram.org/a", "https://guest@web.telegram.org/a",
                    "https://[invalid", "/free", "/a%0d%0a"):
            self.assertEqual(svc._redirect("tg", "/", url), ("redirect", ""))
        self.assertEqual(svc._redirect("tg", "/", "/a/?secret=x#sample"), ("redirect", "/a/"))

    @patch.object(svc, "_exchange")
    def test_no_fallback_or_secret_in_output(self, exchange):
        with self.assertRaises(ValueError):
            svc.inspect({}, ["gpt"], 8123, "")
        with self.assertRaises(ValueError):
            svc.inspect({}, ["https://bad.invalid/"], 8123, "auth")
        exchange.assert_not_called()
        exchange.side_effect = [("redirect", 302, "/a"), TimeoutError("secret")]
        result = svc._check({}, "tg", 8123, "secret")
        self.assertEqual(result["state"], "timeout")
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual([call.args[3][0] for call in exchange.call_args_list], [8123, 8123])
        self.assertEqual(exchange.call_args_list[0].args[2], exchange.call_args_list[1].args[2])

    @patch.object(svc, "_exchange")
    def test_routes_are_on_demand_and_shared_hosts_sampled_once(self, exchange):
        def reply(cfg, host, limit, check=None):
            if check:
                self.assertEqual(check[:2], (8123, "secret"))
                return "normal", 200, ""
            if host == svc.TARGETS["claude"][0]:
                raise TimeoutError
            return {"chain": ["group", "selected" if host == "chatgpt.com" else "other"]}

        exchange.side_effect = reply
        rows = svc.inspect({}, ["yt", "premium", "gpt", "claude"], 8123, "secret")
        self.assertEqual(exchange.call_count, 4)
        self.assertTrue(all("route" not in row and "same" not in row for row in rows))
        self.assertTrue(all(call.args[3] for call in exchange.call_args_list))
        exchange.reset_mock()
        results = svc.daily_routes({})["routes"]
        self.assertCountEqual([r["id"] for r in results], svc.TARGETS)
        self.assertCountEqual([c.args[1] for c in exchange.call_args_list],
                              {target[0] for target in svc.TARGETS.values()})
        self.assertTrue(all(len(call.args) == 3 for call in exchange.call_args_list))
        paths = {r["id"]: r["route"] for r in results}
        self.assertEqual(paths["yt"], paths["premium"])
        self.assertIsNone(paths["claude"])
        self.assertEqual(paths["gpt"]["chain"][-1], "selected")
        self.assertNotIn("secret", json.dumps(rows))

    @patch.object(ip_probe, "resolve", return_value={"name": "selected"})
    @patch.object(ip_probe, "_isolated")
    @patch.object(svc, "inspect", return_value=[{"id": "gpt", "state": "normal"}])
    def test_binding_in_one_process(self, inspect, isolated, resolve):
        isolated.side_effect = lambda *args: contextlib.nullcontext((8123, "auth"))
        for first, last, expected in (("1.1.1.1", "1.1.1.1", "stable"),
                                      ("1.1.1.1", "9.9.9.9", "multiple"),
                                      ("1.1.1.1", "", "unconfirmed"), ("", "", None)):
            responses = iter([{"ip": ip} if ip else {"state": "timeout"} for ip in (first, first, last, last)])
            with patch.object(ip_probe, "_echo", side_effect=lambda *args: next(responses)):
                result = ip_probe.observe({}, "ref", ["gpt"])
            self.assertEqual(result.get("binding"), expected)
            self.assertEqual(bool(result.get("checks")), bool(first))
        self.assertEqual(inspect.call_count, 3)
        self.assertEqual(isolated.call_count, 4)
        self.assertEqual(resolve.call_count, 8)

    @patch.object(ip_probe.isolated, "session")
    def test_only_selected_services_and_exit_hosts_are_routed(self, session):
        raw = {"name": "selected"}
        ip_probe._isolated({}, raw, ["gpt"])
        rules = session.call_args.args[2]
        config = ip_probe.isolated.configuration(raw, 8123, "auth", rules)
        self.assertIn("DOMAIN,api.ip.sb,CHECK", config["rules"])
        self.assertEqual(config["rules"][-2:], ["DOMAIN,chatgpt.com,CHECK", "MATCH,REJECT"])
        self.assertNotIn("claude.ai", str(config))
