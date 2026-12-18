import base64
import json
import os
import socket
import ssl
import unittest
from unittest.mock import patch
from urllib.parse import quote

import yaml

from signalloft import build, formats, subscriptions


UID = "11111111-2222-4333-8444-555555555555"
LINK = "https://feed.invalid/sub"
PROXY = "http://127.0.0.1:7897"
VLESS = f"vless://{UID}@server.invalid:443?"
ROW = "{type: trojan, server: test.invalid, port: 443, password: 00123}"
CORE = "/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo"


def encode(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class DownloadTest(unittest.TestCase):
    @patch("signalloft.subscriptions.PinnedHTTPS")
    @patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("1.1.1.1", 443))])
    def test_only_transport_failure_retries_once_and_next_request_starts_direct(self, dns, connection):
        source = {"url": LINK}
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status, response.length = 200, None
        response.read1.side_effect = [b"ok", b"", b"ok", b""]
        connection.return_value.connect.side_effect = [TimeoutError(), None, None]
        for expected in (["direct", "proxy"], ["direct"]):
            result = subscriptions.fetch(source, PROXY)
            self.assertTrue(result.ok)
            self.assertEqual([item["mode"] for item in result.attempts], expected)
        self.assertEqual([c.args[3] for c in connection.call_args_list], [None, PROXY, None])
        for failure in (ssl.SSLCertVerificationError(), None):
            connection.return_value.connect.side_effect = failure
            response.status = 429
            result = subscriptions.fetch(source, PROXY)
            self.assertFalse(result.ok)
            self.assertEqual(len(result.attempts), 1)

    def exchange(self, headers, body=b"ok", version=b"1.1"):
        # Use the real HTTPResponse.read1 and socket close semantics, without DNS or TCP.
        client, server = socket.socketpair()
        with (
            client, server,
            patch.object(subscriptions.PinnedHTTPS, "connect", lambda c: setattr(c, "sock", client)),
            patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("1.1.1.1", 443))]),
        ):
            server.sendall(b"HTTP/" + version + b" 200 OK\r\n" + headers + b"\r\n\r\n" + body)
            server.shutdown(socket.SHUT_WR)
            return subscriptions.download(LINK)

    def test_connection_close_and_length(self):
        for version, headers, body in (
            (b"1.0", b"Content-Length: 2", b"ok"),
            (b"1.1", b"Content-Length: 2\r\nConnection: close", b"ok"),
            (b"1.1", b"Content-Length: 2", b"ok"),
            (b"1.1", b"Connection: close", b"ok"),
            (b"1.1", b"Transfer-Encoding: chunked", b"2\r\nok\r\n0\r\n\r\n"),
        ):
            with self.subTest(headers=headers, version=version):
                content, meta = self.exchange(headers + b"\r\nSubscription-Userinfo: total=9", body, version)
                self.assertEqual((content, meta), ("ok", {"subscription-userinfo": "total=9"}))

    def test_explicit_reset_only(self):
        _, meta = self.exchange(b"Content-Length: 2\r\nSubscription-Reset-Days: 4\r\nProfile-Update-Interval: 8")
        self.assertEqual(meta, {"subscription-userinfo": "", "subscription-reset-days": "4"})

    def test_truncated_or_oversized_download(self):
        with self.assertRaisesRegex(formats.FormatError, "不完整"):
            self.exchange(b"Content-Length: 3\r\nConnection: close")
        with patch.object(subscriptions, "MAX_BYTES", 2):
            for header in (b"Content-Length: 3", b"Connection: close"):
                with self.subTest(header=header), self.assertRaisesRegex(formats.FormatError, "超过"):
                    self.exchange(header, b"ok!")

    @patch("signalloft.subscriptions.download", return_value=("ok", {}))
    def test_direct_requires_explicit_mode(self, download):
        source = {"url": LINK, "fetch_order": ["proxy"]}
        for proxy in (None, "", "http://remote.invalid", PROXY + "/path", "http://user@127.0.0.1:1"):
            with self.subTest(proxy=proxy):
                self.assertFalse(subscriptions.fetch(source, proxy).ok)
        for order in (None, [], ["unknown"], ["direct", "invalid"]):
            self.assertFalse(subscriptions.fetch(dict(source, fetch_order=order), PROXY).ok)
        download.assert_not_called()
        self.assertTrue(subscriptions.fetch(source, PROXY).ok)
        download.assert_called_once_with(LINK, PROXY)
        download.reset_mock()
        self.assertTrue(subscriptions.fetch(dict(source, fetch_order=["proxy", "direct"]), None).ok)
        download.assert_called_once_with(LINK, None)


class AdapterTest(unittest.TestCase):
    def node(self, body):
        _, nodes, skips = formats.parse(body)
        self.assertEqual(skips, [])
        self.assertEqual(len(nodes), 1)
        return nodes[0]

    def test_yaml_only_root_proxies_and_single_document(self):
        prefix = "# 订阅\n---\nmode: rule\nother: &other\n  proxies: []\n"
        valid = prefix + '"proxies":\n  - ' + ROW + "\nrules: [*other]\n"
        for body in (valid, encode(valid), "  proxies:\n    - " + ROW, "# comment\n- " + ROW):
            self.assertEqual(self.node(body)["password"], "00123")
        for bad in (
            "other:\n  proxies: [" + ROW + "]",
            "proxies: []\nrules: []\n'proxies': [" + ROW + "]",
            valid + "proxies: []",
            valid + "---\nproxies: []",
            "proxies: [&node " + ROW + ", *node]",
            "proxies: [" + ROW[:-1] + ", port: 80}]",
        ):
            with self.subTest(body=bad), self.assertRaises(formats.FormatError):
                formats.parse(bad)

    def test_ss_password_escapes(self):
        literal = "a:%23/!#@?%20+尾"
        auth = "aes-128-gcm:" + literal
        for link in (
            "ss://" + encode(auth + "@server.invalid:443"),
            "ss://" + encode(auth) + "@server.invalid:443",
            "ss://aes-128-gcm:" + quote(literal, safe="") + "@server.invalid:443",
        ):
            self.assertEqual(self.node(link + "#sample")["password"], literal)

    def test_tls_and_tuic_aliases(self):
        self.assertIs(self.node(VLESS + "tls=1&security=tls")["tls"], True)
        self.assertIs(self.node("socks://user:pass@server.invalid:443?tls=true")["tls"], True)
        vmess = dict(add="a.invalid", port=443, id=UID, tls=True, net="ws")
        self.assertIs(self.node("vmess://" + encode(json.dumps(vmess)))["tls"], True)
        node = self.node(f"tuic://{UID}:test@tuic.invalid:443?congestion_control=bbr&udp_relay_mode=native"
                         "&disable_sni=0&reduce_rtt=1")
        self.assertEqual(node["congestion-controller"], "bbr")
        self.assertEqual(node["udp-relay-mode"], "native")
        self.assertIs(node["reduce-rtt"], True)
        self.assertIs(node["disable-sni"], False)
        self.assertIs(self.node(f"tuic://{UID}:test@tuic.invalid:443?disable_sni=1")["disable-sni"], True)

    def test_incompatible_parameters_are_explicit_skips(self):
        good = VLESS + "security=tls&type=grpc&mode=gun&serviceName=service"
        bad = [
            good + "&authority=private.invalid", good.replace("gun", "multi"), good + "&tls=0",
            VLESS + "security=none&pbk=private", VLESS + "security=tls&skipCertVerify=1",
            VLESS + "security=tls&pin_sha256=private", VLESS + "tls=1&TLS=0",
            VLESS + "security=tls&username=private", VLESS + "type=ws&headerType=http",
            VLESS + "type=xhttp&security=tls", "socks5://test@server.invalid:443?tls=1&sni=private.invalid",
        ]
        _, nodes, skipped = formats.parse("\n".join([good, *bad]))
        self.assertEqual(nodes[0]["grpc-opts"]["grpc-service-name"], "service")
        self.assertEqual([s["row"] for s in skipped], list(range(2, len(bad) + 2)))
        self.assertNotIn("private", str(skipped))

    def xhttp(self):
        key = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
        return {
            "type": "vless", "name": "sample", "server": "test.invalid", "port": 443,
            "uuid": UID, "network": "xhttp", "tls": True,
            "encryption": "mlkem768x25519plus.native.1rtt." + key,
            "xhttp-opts": {"path": "/demo", "host": "site.invalid", "mode": "auto",
                           "reuse-settings": {"max-connections": "2-4"}},
        }

    def test_vless_xhttp_yaml(self):
        node = self.xhttp()
        self.assertEqual(self.node(yaml.safe_dump(node)), node)
        for extra in (
            {"type": "vmess"}, {"encryption": "unknown"},
            {"xhttp-opts": {"download-settings": {"server": "localhost"}}},
            {"xhttp-opts": {"download-settings": {"skip-cert-verify": True}}},
            {"xhttp-opts": {"download-settings": {"private-key": "file"}}},
        ):
            with self.subTest(extra=extra), self.assertRaises(formats.FormatError):
                formats.parse(yaml.safe_dump({**node, **extra}))

    @unittest.skipUnless(os.environ.get("SIGNALLOFT_TEST_BUNDLED_CORE"), "requires bundled Mihomo")
    def test_converted_nodes_with_core(self):
        nodes = [
            self.node(yaml.safe_dump(self.xhttp())),
            self.node(VLESS + "tls=1&serverName=site.invalid"),
            self.node("socks5://user:pass@server.invalid:443?tls=1"),
            self.node(f"tuic://{UID}:test@tuic.invalid:443?disable_sni=1&congestion_control=bbr"),
        ]
        profile = build.dump_profile({"proxies": nodes, "rules": ["MATCH,DIRECT"]})
        self.assertTrue(build.validate_profile_text(profile, CORE)[0])
