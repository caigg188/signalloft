import json
import ssl
import unittest
from unittest.mock import Mock, patch

from signalloft import network, sites


def response(code, body=b"", **headers):
    reply = Mock(status=code)
    reply.read.return_value = body
    reply.getheader.side_effect = headers.get
    return reply


class SiteTest(unittest.TestCase):
    def test_catalog_and_fixed_inputs(self):
        rows = sites.catalog()
        self.assertEqual(len(rows), 18)
        self.assertEqual({r["id"] for r in rows if r["quick"]}, {"baidu", "deepseek", "gpt", "tg", "yt", "cf"})
        self.assertEqual(len({r["group"] for r in rows}), 6)
        with patch.object(sites, "_Tunnel") as factory:
            for value in ["https://chatgpt.com/", "gpt?token=private", {}, None, "DIRECT"]:
                with self.assertRaises(ValueError):
                    network.diagnose({}, value)
            factory.assert_not_called()

    def test_http_classification(self):
        cases = [
            ("cf", response(204), "normal"),
            ("google", response(200, b"<html>"), "unexpected"),
            ("tg", response(204), "unexpected"),
            ("tg", response(200, b"<!DOCTYPE html><title>Telegram</title>"), "normal"),
            ("gpt", response(200, b"{}"), "unexpected"),
            ("gpt", response(200, b"<html><title>Just a moment...</title>"), "challenge"),
            ("gpt", response(403, **{"cf-mitigated": "challenge"}), "challenge"),
            ("claude", response(200, b"<html><h1>Not available in your region</h1>"), "region"),
            ("claude", response(200, b"<html><script>'Not available in your region'</script>"), "normal"),
            ("x", response(401), "login"),
            ("x", response(302, Location="/i/flow/login?next=private"), "login"),
            ("yt", response(302, Location="https://accounts.google.com/v3/signin"), "login"),
            ("gpt", response(302, Location="https://chatgpt.com.evil.invalid/login"), "redirect"),
            ("gpt", response(302, Location="http://127.0.0.1:7910"), "redirect"),
            ("netflix", response(403), "denied"),
            ("baidu", response(429), "limited"),
            ("git", response(503), "server"),
        ]
        for key, reply, state in cases:
            with self.subTest(key=key, state=state):
                self.assertEqual(sites._status(sites.SITES[key], reply), state)
                if reply.read.called:
                    reply.read.assert_called_once_with(16384)

    @patch("signalloft.clash_api.request")
    def test_route_correlates_only_live_unique_connection(self, get):
        source = ("127.0.0.1", 12345)
        meta = {"sourceIP": source[0], "sourcePort": "12345", "destinationPort": "443",
                "host": "chatgpt.com", "inboundPort": 7897, "processPath": "private"}
        conn = {"metadata": meta, "chains": ["node", "AI"], "rule": "GeoSite",
                "rulePayload": "category-ai-!cn", "id": "private"}
        for field, other in [("host", "other"), ("destinationPort", 80), ("sourceIP", "127.0.0.2"),
                             ("sourcePort", "12346"), ("inboundPort", 18080)]:
            different = dict(conn, metadata={**meta, field: other})
            get.return_value = {"connections": [different]}
            self.assertIsNone(sites._route({}, source, "chatgpt.com", .4))
            get.return_value["connections"].append(conn)
            self.assertEqual(sites._route({}, source, "chatgpt.com", .4),
                             {"chain": ["AI", "node"], "rule": "GeoSite · category-ai-!cn"})
        get.return_value = {"connections": [conn, conn]}
        self.assertIsNone(sites._route({}, source, "chatgpt.com", .4))
        for data in (None, [], {"connections": [None, {"metadata": None}]}, {"connections": 1}):
            get.return_value = data
            self.assertIsNone(sites._route({}, source, "chatgpt.com", .4))

    @patch("signalloft.clash_api.request", return_value=None)
    @patch("signalloft.sites._Tunnel")
    def test_private_fields_and_redirect_not_forwarded(self, factory, get):
        conn = factory.return_value
        reply = conn.getresponse.return_value.__enter__
        reply.return_value = response(302, Location="https://other.invalid/private")
        result = network.diagnose({}, "gpt")
        factory.assert_called_once_with("127.0.0.1", 7897, timeout=6)
        conn.set_tunnel.assert_called_once_with("chatgpt.com", 443)
        self.assertEqual(conn.request.call_count, 1)
        self.assertEqual(conn.request.call_args.args, ("GET", "/"))
        self.assertEqual(set(conn.request.call_args.kwargs["headers"]), {"Accept", "Accept-Encoding", "User-Agent"})
        self.assertEqual((result["state"], result["status"], result["route"]), ("redirect", 302, None))
        self.assertNotIn("private", json.dumps(result))
        conn.finish.assert_called_once()
        reply.return_value = response(429, **{"Retry-After": "123"})
        self.assertEqual(network.diagnose({}, "gpt")["retry_after"], 123)
        self.assertEqual(sites._retry_seconds("invalid"), 60)

    @patch("signalloft.sites._Tunnel")
    def test_transport_failed_no_fallback(self, factory):
        conn = factory.return_value
        for stage, error, state in [("proxy", ConnectionRefusedError(), "proxy"),
                                    ("connect", OSError(), "connect"),
                                    ("tls", ssl.SSLError(), "tls"),
                                    ("tls", TimeoutError(), "timeout")]:
            conn.stage = stage
            conn.connect.side_effect = error
            result = sites.check({}, "cf")
            self.assertFalse(result["available"])
            self.assertEqual((result["stage"], result["state"]), (stage, state))
            conn.request.assert_not_called()
        self.assertEqual(conn.finish.call_count, 4)
