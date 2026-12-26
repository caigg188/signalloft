import base64
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import yaml

from signalloft import (
    config,
    fetch_routes,
    formats,
    importer,
    network,
    publication,
    rulesets,
    subscriptions,
    util,
    verge,
)
from signalloft.refresh import RefreshManager
from signalloft.state import StateStore


def encode(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


UID = "11111111-2222-4333-8444-555555555555"
FIRST = "trojan://test-one@one.invalid:443?sni=site.invalid#日本"
SECOND = "trojan://test-two@two.invalid:443#美国"
THIRD = "trojan://test-three@three.invalid:443#新加坡"
LINK = "https://subscription.invalid/api/key?token=private-test"


class FormatTest(unittest.TestCase):
    def test_common_links(self):
        ssr = "ssr.invalid:8888:origin:aes-128-cfb:plain:" + encode("pass") + "/?remarks=" + encode("日本")
        vmess = dict(
            v="2",
            ps="香港",
            add="test.invalid",
            id=UID,
            port="443",
            net="ws",
            host="ws.invalid",
            path="/ws",
            tls="tls",
            sni="test.invalid",
            aid="0",
        )
        lines = [
            "ss://" + encode("aes-128-gcm:example") + "@server.invalid:443#香港",
            "ssr://" + encode(ssr),
            "vmess://" + encode(json.dumps(vmess)),
            f"vless://{UID}@vless.invalid:443?security=reality&pbk=test&sid=0001&type=grpc&serviceName=rpc&fp=chrome",
            FIRST,
            "hy2://test@hy.invalid:1234?sni=demo.invalid&obfs=salamander&obfs-password=abcdefgh",
            f"tuic://{UID}:test@tuic.invalid:443?alpn=h3",
            "anytls://test@tls.invalid:443",
            "socks5://a:b@socks.invalid:5432",
        ]
        fmt, items, skips = formats.parse("\ufeff" + encode("\r\n".join(lines)))
        self.assertIn("Base64", fmt)
        self.assertEqual(skips, [])
        self.assertEqual(len(items), 9)
        self.assertEqual(items[2]["ws-opts"]["headers"]["Host"], "ws.invalid")
        self.assertEqual(items[3]["reality-opts"]["short-id"], "0001")
        self.assertEqual(items[3]["grpc-opts"]["grpc-service-name"], "rpc")
        self.assertEqual(items[5]["type"], "hysteria" + "2")
        self.assertEqual(items[6]["alpn"], ["h3"])
        self.assertEqual(formats.parse(FIRST)[1][0]["server"], "one.invalid")

    def test_structural_safety(self):
        source = "name: ON\ntype: trojan\nserver: example.invalid\nport: 443\npassword: 00123\n"
        self.assertEqual(formats.parse(source)[1][0]["password"], "00123")
        for bad in (
            source + "port: 8888",
            source + "dialer-proxy: a",
            source + "skip-cert-verify: true",
            "proxies: [&node {name: x}, *node]",
            "proxy-providers: {test: {url: https://example.invalid}}",
            "proxies: []",
            "<html>key=private",
            "ss://bogus",
            "unknown://no",
            "AQ==",
            FIRST.replace("one.invalid", "127.0.0.1"),
            "hy2://x@y.example:88?insecure=1",
        ):
            with self.subTest(text=bad), self.assertRaises(formats.FormatError):
                formats.parse(bad)
        _, good, skipped = formats.parse("\n".join([FIRST, FIRST.replace("日本", "东京"), SECOND, "bogus://test"]))
        self.assertEqual((len(good), len(skipped)), (2, 2))
        self.assertEqual([s["row"] for s in skipped], [2, 4])

    def test_remote_limits(self):
        for bad in (
            "http://example.org/sub",
            "https://localhost/x",
            "https://192.168.0.3/",
            "https://foo@server.invalid/",
            "https://[::1]/",
            "https://169.254.169.254/",
            "https://site.local/a",
            "https://[::ffff:127.0.0.1]/",
        ):
            with self.subTest(url=bad), self.assertRaises(formats.FormatError):
                subscriptions.remote_url(bad)
        with (
            patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("127.0.0.1", 443))]),
            patch("socket.create_connection") as sock,
        ):
            with self.assertRaises(formats.FormatError):
                subscriptions.download(LINK)
            sock.assert_not_called()

    @patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("1.1.1.1", 443))])
    def test_selected_proxy_tunnel_pins_public_ip_and_never_sends_proxy_auth_in_get(self, dns):
        via = ({"clash": {}}, {"name": "selected"})
        with patch("signalloft.isolated.session") as session, patch("signalloft.subscriptions.PinnedHTTPS") as conn:
            session.return_value.__enter__.return_value = (4321, "secret")
            response = conn.return_value.getresponse.return_value.__enter__.return_value
            response.status, response.length = 200, 0
            subscriptions.download(LINK, via=via)
            session.assert_called_once_with(*via, ["IP-CIDR,1.1.1.1/32,CHECK,no-resolve"], "fetch")
            self.assertEqual(conn.call_args.args[:4], ("subscription.invalid", 443, "1.1.1.1", "http://127.0.0.1:4321"))
            self.assertEqual(conn.call_args.args[-1], "secret")
            headers = conn.return_value.request.call_args.kwargs["headers"]
            self.assertEqual(headers["Host"], "subscription.invalid")
            self.assertNotIn("Proxy-Authorization", headers)
            session.return_value.__exit__.assert_called_once()
            session.reset_mock()
            dns.return_value.append((0, 0, 0, 0, ("127.0.0.1", 443)))
            with self.assertRaisesRegex(ValueError, "内网"):
                subscriptions.download(LINK, via=via)
            session.assert_not_called()

    @patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("1.1.1.1", 443))])
    def test_no_proxy_retry_after_private_core_startup_or_tls_failure(self, dns):
        src = {"url": LINK, "fetch_node": "ref", "fetch_order": ["node", "proxy"]}
        route = fetch_routes.Route({}, dict(ref="ref", label="other", name="node", country="JP"))
        with patch("signalloft.isolated.session") as session, patch("signalloft.subscriptions.PinnedHTTPS") as conn:
            session.side_effect = OSError("sensitive details")
            result = subscriptions.fetch(src, "http://127.0.0.1:1", config={}, route=route)
            self.assertIn("无法启动", result.error)
            self.assertNotIn("sensitive", str(result.attempts))
            conn.assert_not_called()
            session.side_effect = None
            session.return_value.__enter__.return_value = (4321, "secret")
            conn.return_value.connect.side_effect = subscriptions.ssl.SSLCertVerificationError()
            result = subscriptions.fetch(src, "http://127.0.0.1:1", config={}, route=route)
            self.assertIn("证书", result.error)
            self.assertEqual(len(result.attempts), 1)
            self.assertEqual(conn.call_count, 1)

    @patch("signalloft.subscriptions.PinnedHTTPS")
    @patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("1.1.1.1", 443))])
    def test_download_redirection_and_truncation(self, dns, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        for status, size in [(302, 0), (200, subscriptions.MAX_BYTES + 1), (200, 77), (429, 0)]:
            response.status, response.length, response.read1.return_value = status, size, b""
            with self.assertRaises(formats.FormatError):
                subscriptions.download(LINK)
        response.status, response.length = 200, None
        response.read1.side_effect = [b"ok", b""]
        self.assertEqual(subscriptions.download(LINK)[0], "ok")
        self.assertEqual(
            connection.return_value.request.call_args.kwargs["headers"]["Host"], "subscription.invalid"
        )


class PublicationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        path = self.root / "config.yaml"
        self.assertTrue(config.initialize(path))
        self.assertFalse(config.initialize(path))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.cfg = config.load_config(path)
        self.cfg["clash"].update(data_dir=str(self.root / "verge"), unix_socket="", api="http://127.0.0.1:1")
        self.store = StateStore(self.cfg)
        self.refresh = RefreshManager(self.cfg, self.store)
        self.imports = importer.Imports(self.refresh)
        self.profile = self.root / "current.yaml"
        if not os.environ.get("SIGNALLOFT_TEST_BUNDLED_CORE"):
            mock = patch("signalloft.build.validate_profile_text", return_value=(True, "ok"))
            mock.start()
            self.addCleanup(mock.stop)

    def preview(self, value, label="示例"):
        return self.imports.preview(dict(value=value, label=label, mode="direct"))

    def commit(self, view, indices=(0,), future=False):
        return self.imports.commit(view["ticket"], [view["nodes"][i]["ref"] for i in indices], future)

    def revision(self, sid):
        return subscriptions.revision(config.load_sources(self.cfg), self.store.state, sid)

    def inline(self, sid):
        path = self.root / "config.yaml"
        data = yaml.safe_load(path.read_text())
        entry = publication.source_path(self.cfg, sid)
        data["sources"] = [yaml.safe_load(entry.read_text())]
        data["extra"] = "~/keep-this"
        path.write_text(yaml.safe_dump(data, allow_unicode=True))
        entry.unlink()
        self.cfg["sources"] = config.load_config(path)["sources"]
        return path

    def routes(self):
        return fetch_routes.catalog(self.cfg, config.load_sources(self.cfg), self.store.load_source_cache)

    def save_route(self, sid, mode):
        return self.refresh.request(only=sid, change=dict(revision=self.revision(sid), mode=mode, refresh=False))

    @patch("signalloft.subscriptions.download", return_value=(FIRST + "\n" + SECOND, {}))
    def test_selected_route_binds_own_cached_connection_and_never_rebinds_by_name(self, download):
        sid = self.commit(self.preview(LINK))["source"]
        self.assertEqual(len(self.routes()), 1)
        ref, route = next(iter(self.routes().items()))
        self.assertNotIn(".invalid", str(route.display))
        self.assertNotIn("test-one", str(route.display))
        self.inline(sid)
        self.save_route(sid, dict(ref=ref, fallback=True))
        download.reset_mock()
        download.return_value = (FIRST.replace("日本", "东京"), {})
        self.refresh.refresh(force=True, only=sid)
        download.assert_called_once_with(LINK, via=(self.cfg, route.proxy))
        self.assertEqual(self.routes()[ref].display["name"], "东京")
        row = self.store.state["sources"][sid]
        self.assertEqual(row["attempts"][0]["node"]["name"], "日本")
        self.assertGreaterEqual(row["attempts"][0]["elapsed_ms"], 0)
        cached = self.store.load_source_cache(sid)
        cached["nodes"][0]["proxy"]["port"] += 1
        self.store.save_source_cache(sid, cached)
        download.reset_mock()
        self.refresh.refresh(force=True, only=sid)
        row = self.store.state["sources"][sid]
        self.assertTrue(row["stale"])
        self.assertTrue(row["attempts"][0]["missing"])
        self.assertNotIn(ref, self.routes())
        self.assertIsNone(fetch_routes.status(config.load_sources(self.cfg)[0], self.routes())["fetch_node"])
        with self.assertRaisesRegex(ValueError, "失效"):
            self.save_route(sid, dict(ref=ref, fallback=False))
        download.assert_not_called()
        self.save_route(sid, "direct")
        self.assertNotIn("fetch_node", config.load_sources(self.cfg)[0])

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_node_fallback_requires_explicit_consent_and_a_network_error(self, download):
        sid = self.commit(self.preview(LINK))["source"]
        other = self.commit(self.preview(FIRST, "手动"))["source"]
        routes = self.routes()
        self.assertEqual(len(routes), 2)
        ref = next(k for k, v in routes.items() if v.display["source"] == other)
        for fallback, error, expected in (
            (False, subscriptions.TransportError("连接超时"), ["node"]),
            (True, formats.FormatError("拉取失败，HTTP 403"), ["node"]),
            (True, ("invalid", {}), ["node"]),
            (True, subscriptions.TransportError("连接超时"), ["node", "proxy"]),
        ):
            with self.subTest(fallback=fallback, error=error):
                self.save_route(sid, dict(ref=ref, fallback=fallback))
                download.reset_mock()
                download.side_effect = [error, (FIRST, {})]
                self.refresh.refresh(force=True, only=sid)
                row = self.store.state["sources"][sid]
                self.assertEqual(download.call_count, len(expected))
                self.assertEqual([a["mode"] for a in row["attempts"]], expected)
                self.assertEqual(row["attempts"][0]["node"]["label"], "手动")
                self.assertNotIn("private-test", str(row))
                self.assertNotIn("test-one", str(row["attempts"]))
                self.assertEqual(bool(row["stale"]), len(expected) == 1)
        self.assertEqual(download.call_args.args, (LINK, self.cfg["fetch_proxy"]))

    @patch("signalloft.subscriptions.download", return_value=(SECOND, {}))
    def test_batch_pinned_routes_validate_all_before_fetch_and_save_individual_choices(self, download):
        self.commit(self.preview(FIRST, "本机"))
        ref, route = next(iter(self.routes().items()))
        request = self.registry(LINK, "https://other.invalid")
        for invalid in ("node", {"ref": ref}, {"ref": ref, "fallback": 1}, {"ref": "0"*64, "fallback": False},
                        {"ref": ref, "fallback": True, "server": "localhost"}):
            with self.subTest(mode=invalid), self.assertRaises(ValueError):
                self.imports.preview(dict(request, modes={"1": invalid}))
        download.assert_not_called()
        mode = {"ref": ref, "fallback": False}
        single = self.imports.preview(dict(value=LINK, mode=mode))
        self.assertIn("指定节点", single["mode"])
        download.assert_called_once_with(LINK, via=(self.cfg, route.proxy))
        download.reset_mock()
        view = self.imports.preview(dict(request, mode=mode, modes={"1": "proxy"}))
        self.assertEqual(view["mode"], "按来源设置")
        self.assertNotIn(ref, str(view))
        download.assert_any_call(LINK, via=(self.cfg, route.proxy))
        download.assert_any_call("https://other.invalid", self.cfg["fetch_proxy"])
        self.commit(view, (0, 1))
        saved = {s["url"]: s for s in config.load_sources(self.cfg) if s.get("url")}
        self.assertEqual(saved[LINK]["fetch_node"], ref)
        self.assertEqual(saved[LINK]["fetch_order"], ["node"])
        self.assertEqual(saved["https://other.invalid"]["fetch_order"], ["proxy"])
        self.assertNotIn("fetch_node", saved["https://other.invalid"])

    @patch("signalloft.subscriptions.download")
    def test_mutual_fetch_uses_frozen_snapshot_and_rechecks_before_commit(self, download):
        urls = [LINK, "https://second.invalid/sub"]
        download.side_effect = lambda url, *a, **kw: ((FIRST if url == LINK else SECOND), {})
        ids = [self.commit(self.preview(url, "示例" + str(i)))["source"] for i, url in enumerate(urls)]
        routes = {r.display["source"]: r for r in self.routes().values()}
        for sid, other in zip(ids, reversed(ids)):
            self.save_route(sid, dict(ref=routes[other].display["ref"], fallback=False))
        download.reset_mock()
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        for url, other in zip(urls, reversed(ids)):
            download.assert_any_call(url, via=(self.cfg, routes[other].proxy))
        self.assertEqual(download.call_count, 2)
        view = self.imports.preview({"value": "https://third.invalid/sub",
                                     "mode": dict(ref=routes[ids[0]].display["ref"], fallback=False)})
        before = self.profile.read_bytes()
        cache = self.store.load_source_cache(ids[0])
        cache["nodes"][0]["proxy"]["dialer-proxy"] = "other"
        self.store.save_source_cache(ids[0], cache)
        self.assertNotIn(routes[ids[0]].display["ref"], self.routes())
        with self.assertRaisesRegex(ValueError, "失效"):
            self.commit(view)
        self.assertEqual(len(config.load_sources(self.cfg)), 2)
        self.assertEqual(self.profile.read_bytes(), before)

    def test_legacy_vless_xhttp_null_flow_is_optional_only_for_the_temporary_connection(self):
        raw = dict(type="vless", name="香港", server="service.invalid", port=443, uuid=UID,
                   network="xhttp", tls=False, udp=True, cipher="auto", alterId=0)
        raw["xhttp-opts"] = {"path": "/path", "host": "service.invalid"}
        sid = self.commit(self.preview(yaml.safe_dump({"proxies": [raw]}, allow_unicode=True)))["source"]
        cache = self.store.load_source_cache(sid)
        legacy = cache["nodes"][0]["proxy"]
        legacy["flow"] = None
        self.store.save_source_cache(sid, cache)
        ref = subscriptions.identity(self.cfg, subscriptions.cached_nodes(cache)[0])
        route = self.routes()[ref]
        self.assertNotIn("flow", route.proxy)
        self.assertEqual(route.proxy["xhttp-opts"], raw["xhttp-opts"])
        self.assertEqual(self.store.load_source_cache(sid), cache)
        legacy["flow"] = "xtls-rprx-vision"
        self.store.save_source_cache(sid, cache)
        self.assertNotIn(ref, self.routes())
        self.assertEqual(next(iter(self.routes().values())).proxy["flow"], legacy["flow"])
        for field in ("uuid", "server", "dialer-proxy"):
            with self.subTest(field=field):
                bad = {**legacy, "flow": None, field: None}
                row = dict(cache["nodes"][0], proxy=bad)
                self.store.save_source_cache(sid, dict(cache, nodes=[row]))
                self.assertEqual(self.routes(), {})

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {"subscription-reset-date": "2099-03-14"}))
    def test_reset_rule_follows_source_and_does_not_touch_profile_or_usage(self, download):
        sid = self.commit(self.preview(LINK))["source"]
        self.assertEqual(self.store.state["sources"][sid]["reset_date"], "2099-03-14")
        self.assertEqual(self.store.load_source_cache(sid)["reset_date"], "2099-03-14")
        main = self.inline(sid)
        other = self.commit(self.preview("https://second.invalid", "独立"))["source"]
        download.reset_mock()
        state, profile = self.store.state, self.profile.read_bytes()
        rules = {sid: {"mode": "month", "day": 0}, other: {"mode": "cycle", "anchor": "2024-02-29", "interval": 30}}
        for key, rule in rules.items():
            old = self.revision(key)
            with self.refresh._lock:
                self.assertFalse(self.refresh.save_reset_rule(key, old, rule))
            self.assertTrue(self.refresh.save_reset_rule(key, old, rule))
            with self.assertRaisesRegex(ValueError, "已变化"):
                self.refresh.save_reset_rule(key, old, {"mode": "auto"})
            change = dict(mode="proxy", revision=self.revision(key), refresh=False)
            self.assertEqual(self.refresh.request(only=key, change=change), {"saved": True})
        current = config.load_sources(config.load_config(main))
        self.assertEqual({row["id"]: row["reset_rule"] for row in current}, rules)
        self.assertTrue(all(row["fetch_order"] == ["proxy"] for row in current))
        self.assertEqual(yaml.safe_load(main.read_text())["extra"], "~/keep-this")
        self.assertEqual(self.store.state, state)
        self.assertEqual(self.profile.read_bytes(), profile)
        download.assert_not_called()

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_update_modes_without_fetch_and_reject_stale_writes(self, download):
        sid = self.commit(self.imports.preview({"value": LINK}))["source"]
        self.assertEqual(config.load_sources(self.cfg)[0]["fetch_order"], ["direct", "proxy"])
        main = self.inline(sid)
        other = self.commit(self.preview("https://second.invalid", "独立"))["source"]
        preview = self.imports.preview({"source": sid})
        download.reset_mock()
        state = self.store.state
        before = self.profile.read_bytes()
        for key, mode in [(other, "proxy"), (sid, "direct"), (sid, "direct,proxy")]:
            change = dict(mode=mode, revision=self.revision(key), refresh=False)
            self.assertEqual(self.refresh.request(only=key, change=change), {"saved": True})
            with self.assertRaisesRegex(ValueError, "已变化"):
                self.refresh.request(only=key, change=change)
            rows = {s["id"]: s for s in config.load_sources(config.load_config(main))}
            self.assertEqual(rows[key]["fetch_order"], mode.split(","))
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.commit(preview)
        self.assertEqual(yaml.safe_load(main.read_text())["extra"], "~/keep-this")
        self.assertEqual(before, self.profile.read_bytes())
        self.assertEqual(state, self.store.state)
        download.assert_not_called()

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_job_tracks_fallback_and_stale_source_without_overwriting_success(self, download):
        sid = self.commit(self.preview(LINK))["source"]
        download.reset_mock()
        failed = subscriptions.TransportError("连接超时")
        download.side_effect = [failed, (FIRST, {})]
        ticket = self.refresh.request(only=sid, change=dict(
            revision=self.revision(sid), mode="direct,proxy", refresh=True))["ticket"]
        self.refresh._thread.join(5)
        self.assertEqual([call.args[1] for call in download.call_args_list], [None, self.cfg["fetch_proxy"]])
        first = self.refresh.job(ticket)
        self.assertTrue(first["done"] and first["rows"][sid]["ok"])
        self.assertFalse(first["rows"][sid]["changed"])
        self.assertEqual([a["mode"] for a in first["rows"][sid]["attempts"]], ["direct", "proxy"])
        old = self.store.state["sources"][sid]["last_success_at"]
        download.side_effect = formats.FormatError("HTTP 401")
        ticket2 = self.refresh.request(only=sid)["ticket"]
        self.refresh._thread.join(5)
        row = self.refresh.job(ticket2)["rows"][sid]
        self.assertEqual(download.call_count, 3)
        self.assertFalse(row["ok"])
        self.assertTrue(row["stale"])
        self.assertEqual(row["last_success_at"], old)
        self.assertIn("401", row["error"])
        self.assertEqual(self.refresh.job(ticket), first)
        self.assertIsNone(self.refresh.job("unknown"))

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_mode_persists_even_if_new_route_fails_and_old_job_cannot_publish(self, download):
        sid = self.commit(self.preview(LINK))["source"]
        download.side_effect = subscriptions.TransportError("连接超时")
        ticket = self.refresh.request(only=sid, change=dict(
            revision=self.revision(sid), mode="proxy", refresh=True))["ticket"]
        self.refresh._thread.join(5)
        self.assertEqual(config.load_sources(self.cfg)[0]["fetch_order"], ["proxy"])
        self.assertFalse(self.refresh.job(ticket)["rows"][sid]["ok"])
        self.assertEqual(download.call_count, 2)
        self.assertIsNotNone(download.call_args.args[1])
        download.side_effect = None
        download.return_value = (FIRST.replace("test-one", "test-new"), {})
        self.commit(self.imports.preview({"source": sid}))
        with patch("signalloft.build.validate_profile_text", return_value=(False, "timeout")):
            ticket = self.refresh.request(only=sid)["ticket"]
            self.refresh._thread.join(5)
        self.assertFalse(self.refresh.job(ticket)["rows"][sid]["ok"])

    @staticmethod
    def rotating_node(index, version, **changes):
        label = hashlib.sha256(f"{version}:{index}".encode()).hexdigest()[:44]
        return {"name": f"日本 {index}", "type": "anytls", "server": label + ".edge.pool.invalid",
                "port": 443, "password": "sample-credential", "sni": "service.invalid",
                "skip-cert-verify": False, "alpn": ["h2", "http/1.1"], **changes}

    @staticmethod
    def feed(rows):
        return yaml.safe_dump({"proxies": list(rows)}), {}

    @classmethod
    def template_node(cls, i, version, modern=False, **changes):
        fields = {"client-fingerprint": "chrome"} if modern else {"udp-over-tcp": True}
        return cls.rotating_node(i, version, **{"udp": True, **fields, **changes})

    @patch("signalloft.subscriptions.download")
    def test_upgrade_keeps_partial_selection_when_excluded_row_reuses_old_connection(self, download):
        make = self.template_node
        download.return_value = self.feed(make(i, 1) for i in range(49))
        sid = self.commit(self.preview(LINK), range(29), True)["source"]
        # Simulate the previous release, before feed bindings were written.
        self.store.update(lambda state: state["selections"][sid].pop("feed"))
        cache = self.store.load_source_cache(sid)
        cache.pop("feed")
        self.store.save_source_cache(sid, cache)
        prior = self.store.state["selections"][sid]
        download.return_value = self.feed(make(i, 2) for i in reversed(range(49)))
        self.refresh.refresh(only=sid)
        policy = self.store.state["selections"][sid]
        self.assertEqual({k: v for k, v in policy.items() if k != "feed"}, prior)
        self.assertEqual(self.store.load_source_cache(sid)["feed"], policy["feed"])
        # An excluded name now has the address and credentials from a previous generation.
        rows = [make(i, 3) for i in range(49)]
        rows[-1] = dict(make(0, 1), name=rows[-1]["name"])
        download.return_value = self.feed(rows)
        view = self.imports.preview({"source": sid})
        self.assertEqual(view["nodes"][-1]["match"], "excluded")
        self.refresh.refresh(only=sid)
        current = self.store.load_source_cache(sid)
        self.assertEqual({n["original_name"] for n in current["nodes"]}, {make(i, 1)["name"] for i in range(29)})
        self.assertTrue(self.store.state["sources"][sid]["ok"])
        self.assertEqual(len(current["nodes"]), 29)
        self.assertEqual(len(self.store.state["selections"][sid]["excluded_names"]), 20)

    @patch("signalloft.subscriptions.download")
    def test_template_review_preserves_29_and_recovers_only_after_publication(self, download):
        def feed(version, size):
            return self.feed(self.template_node(i, version, version > 1, **{"skip-cert-verify": i >= size})
                             for i in reversed(range(65)))

        download.return_value = feed(1, 35)
        sid = self.commit(self.preview(LINK), range(3, 35), True)["source"]
        cache = self.store.load_source_cache(sid)
        before = self.profile.read_bytes()
        download.return_value = feed(2, 49)
        with patch("signalloft.tg_channel.alert", return_value=True) as alert:
            self.refresh.refresh(only=sid)
            self.assertEqual(self.store.load_source_cache(sid), cache)
            self.assertEqual(self.profile.read_bytes(), before)
            row = self.store.state["sources"][sid]
            self.assertTrue(row["needs_review"] and row["stale"])
            self.assertEqual(row["candidate"]["raw_count"], 65)
            self.assertEqual(row["incident"]["code"], "template")
            self.assertEqual((util.parse_iso(row["next_refresh_at"]) -
                              util.parse_iso(row["last_attempt_at"])).total_seconds(), 6 * 3600)
            self.assertFalse(self.refresh.due())
            self.assertEqual(alert.call_count, 1)
            self.assertFalse(alert.call_args.args[3])
            view = self.imports.preview({"source": sid})
            review = view["review"]
            self.assertEqual([review[k] for k in ("previous", "available_before", "available", "suggested",
                                                  "new", "excluded", "skipped", "missing")],
                             [32, 35, 49, 32, 14, 3, 16, 0])
            self.assertEqual(review["fields"], ["client-fingerprint", "server", "udp-over-tcp"])
            self.assertTrue(view["groups"])
            self.assertFalse(any(n["selected"] for n in view["nodes"]))
            for secret in ("edge.pool.invalid", "service.invalid", LINK, "template_grant"):
                self.assertNotIn(secret, str([view, row, alert.call_args.args[4]]))
            keep = [n["ref"] for n in view["nodes"] if n["match"] == "suggested"][3:]
            self.assertEqual(len(keep), 29)
            with patch("signalloft.build.validate_profile_text", return_value=(False, "timeout")):
                with self.assertRaises(ValueError):
                    self.imports.commit(view["ticket"], keep, True)
            self.assertEqual(alert.call_count, 1)
            self.assertTrue(self.store.state["alerts"][sid]["alerted"])
            result = self.imports.commit(view["ticket"], keep, True)
            self.assertEqual(self.imports.commit(view["ticket"], keep, True), result)
            self.assertEqual(alert.call_count, 2)
            self.assertTrue(alert.call_args.args[3])
        state = self.store.state
        self.assertFalse(state["alerts"][sid]["alerted"])
        self.assertEqual(state["sources"][sid]["incident"]["via"], "manual")
        self.assertEqual(len(state["selections"][sid]["excluded_names"]), 20)
        self.assertNotIn("template_grant", state["selections"][sid])
        download.return_value = feed(3, 49)
        self.refresh.refresh(only=sid)
        fresh = self.store.load_source_cache(sid)
        self.assertEqual(len(fresh["nodes"]), 29)
        self.assertEqual({n["proxy"]["server"] for n in fresh["nodes"]},
                         {self.template_node(i, 3)["server"] for i in range(29)})
        self.assertNotIn("udp-over-tcp", fresh["nodes"][0]["proxy"])

    @patch("signalloft.subscriptions.download")
    def test_scoped_grant_never_accepts_new_rows_pins_or_a_different_transition(self, download):
        def feed(v, modern=False, count=4, **changes):
            download.return_value = self.feed(self.template_node(i, v, modern, **changes) for i in range(count))

        feed(1)
        sid = self.commit(self.preview(LINK), range(4), True)["source"]
        feed(2, True)
        view = self.imports.preview({"source": sid})
        refs = [n["ref"] for n in view["nodes"]]
        self.imports.commit(view["ticket"], refs, True, remember=True)
        with self.assertRaises(ValueError):
            self.imports.commit(view["ticket"], refs, True, remember=False)
        feed(3)
        self.refresh.refresh(only=sid)
        self.assertTrue(self.store.state["sources"][sid]["stale"])
        self.commit(self.imports.preview({"source": sid}), range(4), True)
        before = self.store.load_source_cache(sid)
        for count, changes in ((5, {}), (4, {"udp-over-tcp": True}), (4, {"ip-version": "ipv4"})):
            feed(4, True, count, **changes)
            self.refresh.refresh(only=sid)
            self.assertEqual(self.store.load_source_cache(sid), before)
        feed(4, True)
        old_route = next(iter(self.routes()))
        self.save_route(sid, dict(ref=old_route, fallback=False))
        self.refresh.refresh(only=sid)
        self.assertEqual(self.store.state["sources"][sid]["incident"]["code"], "pinned")
        self.assertEqual(self.store.load_source_cache(sid), before)
        view = self.imports.preview({"source": sid})
        self.assertEqual(view["review"]["pinned"], 1)
        with self.assertRaisesRegex(ValueError, "指定拉取节点"):
            self.commit(view, range(4))
        self.save_route(sid, "direct")
        self.refresh.refresh(only=sid)
        info = self.store.state["sources"][sid]
        self.assertTrue(info["ok"] and info["review"]["auto"])
        self.assertNotIn(old_route, self.routes())
        preview = self.imports.preview({"source": sid})
        self.refresh.save_matching(sid, self.revision(sid), "strict")
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.commit(preview)
        self.assertNotIn("template_grant", self.store.state["selections"][sid])
        feed(5)
        self.commit(self.imports.preview({"source": sid}), range(4), True)
        feed(6, True)
        view = self.imports.preview({"source": sid})
        self.assertFalse(view["review"]["suggested"])
        with self.assertRaises(ValueError):
            self.imports.commit(view["ticket"], [view["nodes"][0]["ref"]], True, remember=True)

    @patch("signalloft.subscriptions.download")
    def test_fixed_host_template_tiny_pool_cannot_be_remembered_or_replayed(self, download):
        def feed(modern, swap=False):
            return self.feed(self.template_node(i, 1, modern, server=f"jp{1-i if swap else i}.edge.pool.invalid")
                             for i in range(2))

        download.return_value = feed(False)
        sid = self.commit(self.preview(LINK), range(2))["source"]
        download.return_value = feed(True, swap=True)
        self.assertFalse(self.imports.preview({"source": sid})["review"]["suggested"])
        download.return_value = feed(True)
        view = self.imports.preview({"source": sid})
        self.assertEqual(view["review"]["suggested"], 2)
        self.assertEqual(view["review"]["fields"], ["client-fingerprint", "udp-over-tcp"])
        self.assertFalse(view["review"]["can_remember"])
        with self.assertRaisesRegex(ValueError, "不能授权"):
            self.imports.commit(view["ticket"], [view["nodes"][0]["ref"]], False, remember=True)
        self.cfg["server"]["sub_token"] = "different"
        with self.assertRaisesRegex(ValueError, "密钥"):
            self.commit(view)

    @patch("signalloft.subscriptions.download")
    def test_template_and_exact_rows_share_one_decision_without_crossing_source_boundaries(self, download):
        make = self.template_node
        old = self.feed(make(i, 1) for i in range(4))
        updated = self.feed([make(3, 1)] + [make(i, 2, True) for i in range(3)])
        download.return_value = old
        sid = self.commit(self.preview(LINK), range(4), True)["source"]
        other = self.commit(self.preview("https://other.invalid/feed", "另一来源"), range(4), True)["source"]
        download.return_value = updated
        view = self.imports.preview({"source": sid})
        self.assertEqual((view["review"]["suggested"], view["review"]["matched"]), (3, 1))
        self.assertTrue(view["review"]["can_remember"])
        self.imports.commit(view["ticket"], [n["ref"] for n in view["nodes"]], True, remember=True)
        download.return_value = old
        self.commit(self.imports.preview({"source": sid}), range(4), True)
        download.return_value = updated
        original = self.store.load_source_cache(other)
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        state = self.store.state
        self.assertEqual(self.store.load_source_cache(other), original)
        self.assertTrue(state["sources"][other]["needs_review"])
        self.assertTrue(state["sources"][sid]["review"]["auto"])
        self.assertEqual(state["profile"]["sources"], {sid: 4, other: 4})
        self.assertNotIn("template_grant", state["selections"][other])

    @patch("signalloft.subscriptions.download")
    def test_template_unsafe_and_insufficient_evidence_never_grant(self, download):
        make = self.template_node
        download.return_value = self.feed(make(i, 1) for i in range(6))
        sid = self.commit(self.preview(LINK), range(3), True)["source"]
        download.return_value = self.feed(make(i, 2, True) for i in range(3))
        view = self.imports.preview({"source": sid})
        self.assertFalse(view["review"]["can_remember"])
        download.return_value = self.feed(make(i, 1) for i in range(6))
        self.commit(self.imports.preview({"source": sid}), range(4), True)
        before = self.store.load_source_cache(sid)
        cases = [{"port": 8080}, {"sni": "different.invalid"}, {"password": "changed"},
                 {"client-fingerprint": "firefox"}, {"ip-version": "ipv4"}, {"udp": False},
                 {"server": make(2, 1)["server"]}, {"server": make(5, 1)["server"]},
                 {"name": "日本 2"}, {"name": "日本 4"}, {"skip-cert-verify": True},
                 {"server": "198.51.100.1"}, {"alpn": ["h2"]}]
        for changes in cases:
            with self.subTest(fields=list(changes)):
                download.return_value = self.feed([make(0, 2, True, **changes)] +
                                                  [make(i, 2, True) for i in range(1, 6)])
                view = self.imports.preview({"source": sid})
                self.assertFalse(view["review"]["suggested"])
                self.refresh.refresh(only=sid)
                self.assertEqual(self.store.load_source_cache(sid), before)
        download.return_value = self.feed(make(i, 2, True) for i in range(6))
        view = self.imports.preview({"source": sid})
        self.assertTrue(view["review"]["can_remember"])
        self.imports.sessions[view["ticket"]]["expires"] = 0
        with self.assertRaisesRegex(ValueError, "预览已过期"):
            self.commit(view)
        path = publication.source_path(self.cfg, sid)
        path.write_text(yaml.safe_dump(dict(yaml.safe_load(path.read_text()), url="https://other.invalid/new")))
        view = self.imports.preview({"source": sid})
        self.assertTrue(view["reselect"])
        self.assertFalse(view["review"]["suggested"])

    @patch("signalloft.subscriptions.download")
    def test_server_rotation_keeps_exact_selection_and_publishes_fresh_addresses(self, download):
        def feed(version):
            rows = [self.rotating_node(i, version) for i in range(30)]
            rows.extend(self.rotating_node(i, version, **{"skip-cert-verify": True}) for i in range(30))
            return yaml.safe_dump({"proxies": rows}), {}

        download.return_value = feed(1)
        sid = self.commit(self.preview(LINK), range(30), True)["source"]
        before = set(self.routes())
        for version in (2, 3):
            download.return_value = feed(version)
            view = self.imports.preview({"source": sid})
            self.assertEqual((view["matched"], view["missing"], len(view["skipped"])), (30, 0, 30))
            self.assertTrue(all(n["selected"] and n["match"] == "retained" for n in view["nodes"]))
            self.refresh.refresh(only=sid)
            info = self.store.state["sources"][sid]
            self.assertTrue(info["ok"], info["error"])
            self.assertEqual((info["nodes"], info["raw_count"], info["skipped"]), (30, 60, 30))
            expected = {self.rotating_node(i, version)["server"] for i in range(30)}
            self.assertEqual({p["server"] for p in yaml.safe_load(self.profile.read_text())["proxies"]}, expected)
            after = set(self.routes())
            self.assertEqual(len(after), 30)
            self.assertTrue(before.isdisjoint(after))
            before = after

    @patch("signalloft.subscriptions.download")
    def test_rotation_works_for_validated_inline_sources_without_managed_policy(self, download):
        def data(v):
            return self.feed(dict(name=f"英国 {i}", type="vless", uuid=UID, port=443, tls=True,
                                  server=self.rotating_node(i, v)["server"][:24] + ".pool.invalid",
                                  servername="site.invalid", network="ws", **{"ws-opts": {"path": "/ws"}})
                             for i in range(4))

        sid = "old-inline"
        self.cfg["sources"] = [dict(id=sid, label="旧来源", url=LINK)]
        download.return_value = data(1)
        self.refresh.refresh(force=True)
        self.assertNotIn(sid, self.store.state.get("selections", {}))
        download.return_value = data(2)
        self.assertEqual(self.imports.preview({"source": sid})["matched"], 4)
        self.refresh.refresh(only=sid)
        self.assertTrue(self.store.state["sources"][sid]["ok"])
        self.assertEqual(download.call_count, 3)
        self.assertEqual([n["proxy"]["server"] for n in self.store.load_source_cache(sid)["nodes"]],
                         [n["server"] for n in yaml.safe_load(data(2)[0])["proxies"]])

    @patch("signalloft.subscriptions.download")
    def test_rotation_subset_uses_only_fingerprints_for_unselected_rows(self, download):
        def data(v):
            return self.feed(self.rotating_node(i, v, type="trojan") for i in range(4))

        download.return_value = data(1)
        sid = self.commit(self.preview(LINK), (2,), False)["source"]
        for version in (2, 3):
            prior = self.store.load_source_cache(sid)
            [(pool, hidden)] = prior["rotation_evidence"].items()
            self.assertRegex(pool, "^[a-f0-9]{64}$")
            self.assertEqual(len(hidden), 3)
            for mark, address in hidden.items():
                self.assertRegex(mark, "^[a-f0-9]{64}$")
                self.assertRegex(address, "^[a-f0-9]{64}$")
            self.assertNotIn(self.rotating_node(1, version - 1)["server"], str(prior))
            download.return_value = data(version)
            view = self.imports.preview({"source": sid})
            self.assertEqual([i for i, n in enumerate(view["nodes"]) if n["selected"]], [2])
            self.assertEqual(view["matched"], 1)
            self.refresh.refresh(only=sid)
            current = self.store.load_source_cache(sid)
            self.assertEqual([n["proxy"]["server"] for n in current["nodes"]],
                             [self.rotating_node(2, version)["server"]])
        self.assertEqual(download.call_count, 5)

    @patch("signalloft.subscriptions.download")
    def test_rotation_needs_a_majority_within_one_complete_suffix(self, download):
        make = self.rotating_node
        download.return_value = self.feed(make(i, 1) for i in range(6))
        sid = self.commit(self.preview(LINK), range(6), True)["source"]
        prior = self.store.load_source_cache(sid)
        for count in (1, 2, 3):
            download.return_value = self.feed(make(i, 2 if i < count else 1) for i in range(6))
            view = self.imports.preview({"source": sid})
            self.assertEqual(view["matched"], 6 - count)
            self.refresh.refresh(only=sid)
            self.assertTrue(self.store.state["sources"][sid]["stale"])
            self.assertEqual(self.store.load_source_cache(sid), prior)
        download.return_value = self.feed(make(i, 2 if i < 4 else 1) for i in range(6))
        self.assertEqual(self.imports.preview({"source": sid})["matched"], 6)
        self.commit(self.imports.preview({"source": sid}), (0,), False)
        download.return_value = self.feed(make(i, 3) for i in range(3))
        self.assertEqual(self.imports.preview({"source": sid})["matched"], 0)

    @patch("signalloft.subscriptions.download")
    def test_rotation_does_not_pool_suffixes_or_trust_common_addresses_and_placeholder_names(self, download):
        def data(v):
            rows = []
            for i in range(4):
                token = self.rotating_node(i, v)["server"].partition(".")[0]
                for group, address in enumerate((
                    f"{token}.edge{i % 2}.pool.invalid", f"{token}.co.uk", f"{token}.github.io",
                    f"hk{v}{i}.pool.invalid", f"fixednode0123456789{i}{v}.pool.invalid",
                    f"{token}.fallback.invalid", f"{token}.valid.invalid",
                )):
                    rows.append(self.rotating_node(i, v, server=address,
                                                   name="" if group == 5 else f"日本 {group}-{i}"))
            return self.feed(rows)

        download.return_value = data(1)
        sid = self.commit(self.preview(LINK), range(28), True)["source"]
        download.return_value = data(2)
        view = self.imports.preview({"source": sid})
        self.assertEqual([n["name"] for n in view["nodes"] if n["selected"]],
                         [f"日本 6-{i}" for i in range(4)])
        self.assertEqual(view["missing"], 24)

    @patch("signalloft.subscriptions.download")
    def test_rotation_cannot_replace_an_exact_match_or_reuse_another_address(self, download):
        make = self.rotating_node
        download.return_value = self.feed(make(i, 1) for i in range(6))
        sid = self.commit(self.preview(LINK), range(6), True)["source"]
        rows = [make(i, 2) for i in range(6)]
        rows.append(make(0, 1, name="已改名"))
        download.return_value = self.feed(rows)
        view = self.imports.preview({"source": sid})
        self.assertEqual(view["matched"], 6)
        self.assertTrue(view["nodes"][-1]["selected"])
        self.assertFalse(view["nodes"][0]["selected"])
        rows[1] = make(1, 2, server=make(2, 1)["server"], port=8443)
        download.return_value = self.feed(rows)
        view = self.imports.preview({"source": sid})
        self.assertFalse(view["nodes"][1]["selected"])
        self.assertFalse(view["nodes"][2]["selected"])

    @patch("signalloft.subscriptions.download")
    def test_rotating_selection_survives_reorder_exclusion_and_later_reselection(self, download):
        def feed(version, indices):
            rows = [self.rotating_node(i, version, name={1: "日本", 2: "🇯🇵"}.get(i, f"日本 {i}"))
                    for i in indices]
            download.return_value = (yaml.safe_dump({"proxies": rows}), {})

        def saved():
            return {r["original_name"]: r["name"] for r in self.store.load_source_cache(sid)["nodes"]}

        feed(1, (1, 2, 3, 4))
        sid = self.commit(self.preview(LINK), range(4), True)["source"]
        original = saved()
        feed(2, (2, 1, 4, 3))
        self.commit(self.imports.preview({"source": sid}), (0, 1, 2), True)
        self.assertEqual(saved(), {k: original[k] for k in ("日本", "🇯🇵", "日本 4")})
        feed(3, (1, 2, 4))
        self.commit(self.imports.preview({"source": sid}), (0, 1, 2), True)
        feed(4, (3, 1, 2, 4, 5))
        self.refresh.refresh(only=sid)
        self.assertTrue(self.store.state["sources"][sid]["ok"])
        self.assertEqual(set(saved()), {"日本", "🇯🇵", "日本 4", "日本 5"})
        view = self.imports.preview({"source": sid})
        self.assertFalse(view["nodes"][0]["selected"])
        self.commit(view, (0, 1), False)
        feed(5, (1, 2, 3, 4, 5, 6))
        self.refresh.refresh(only=sid)
        self.assertTrue(self.store.state["sources"][sid]["ok"])
        self.assertEqual(set(saved()), {"日本", "日本 3"})

    @patch("signalloft.subscriptions.download")
    def test_rotating_server_refuses_ambiguous_or_changed_nodes(self, download):
        make = self.rotating_node
        download.return_value = self.feed(make(i, 1) for i in range(1, 6))
        sid = self.commit(self.preview(LINK), range(5), True)["source"]
        initial = self.store.load_source_cache(sid)
        for changes in ({"port": 8443}, {"password": "different-credential"}, {"sni": "other.invalid"},
                        {"alpn": ["http/1.1", "h2"]}, {"type": "trojan"},
                        {"server": "normal.edge.pool.invalid"}, {"server": make(2, 2)["server"].replace("edge.", "other.")},
                        {"server": make(2, 2)["server"].replace("edge.", "extra.edge.")}, {"server": "8.8.8.8"},
                        {"name": "日本 1"}, {"name": "已改名"}, {"name": "已改名", "server": "8.8.8.8"}):
            with self.subTest(fields=list(changes)):
                download.return_value = self.feed(make(i, 2, **(changes if i == 2 else {})) for i in range(1, 6))
                view = self.imports.preview({"source": sid})
                self.assertFalse(view["nodes"][1]["selected"])
                self.refresh.refresh(only=sid)
                self.assertTrue(self.store.state["sources"][sid]["stale"])
                self.assertEqual(self.store.load_source_cache(sid), initial)
        self.cfg["server"]["sub_token"] = "changed"
        download.return_value = self.feed(make(i, 2) for i in range(1, 6))
        view = self.imports.preview({"source": sid})
        self.assertTrue(view["reselect"])
        self.assertFalse(any(n["selected"] for n in view["nodes"]))

    @patch("signalloft.subscriptions.download")
    def test_rotating_names_cannot_restore_an_excluded_twin(self, download):
        make = self.rotating_node
        twins = self.feed([make(1, 1), make(2, 1, name="日本 1")] + [make(i, 1) for i in range(3, 6)])
        download.return_value = twins
        sid = self.commit(self.preview(LINK), range(5), True)["source"]
        rotated = self.feed([make(2, 2, name="日本 1")] + [make(i, 2) for i in range(3, 6)])
        download.return_value = rotated
        view = self.imports.preview({"source": sid})
        self.assertEqual(view["matched"], 3)
        self.assertFalse(view["nodes"][0]["selected"])
        download.return_value = twins
        self.commit(self.imports.preview({"source": sid}), (0, 2, 3, 4), False)
        download.return_value = rotated
        view = self.imports.preview({"source": sid})
        self.assertEqual(view["matched"], 3)
        self.assertFalse(view["nodes"][0]["selected"])
        prior = self.store.load_source_cache(sid)
        self.refresh.refresh(only=sid)
        self.assertTrue(self.store.state["sources"][sid]["stale"])
        self.assertEqual(self.store.load_source_cache(sid), prior)

    @patch("signalloft.subscriptions.download")
    def test_rotating_server_requires_verified_same_source_and_respects_legacy_pin(self, download):
        make = self.rotating_node
        download.return_value = self.feed(make(i, 1) for i in range(3))
        sid = self.commit(self.preview(LINK), range(3))["source"]
        initial = self.store.load_source_cache(sid)
        download.return_value = self.feed(make(i, 2) for i in range(3))
        self.assertEqual(self.imports.preview({"source": sid})["matched"], 3)
        foreign = [dict(n, source_id="other") for n in initial["nodes"]]
        for fields in ({"validated": False}, {"nodes": foreign}, {"rotation_evidence": {"bad": 1}}):
            self.store.save_source_cache(sid, {**initial, **fields})
            self.assertEqual(self.imports.preview({"source": sid})["matched"], 0)
        self.store.save_source_cache(sid, initial)
        entry = publication.source_path(self.cfg, sid)
        row = yaml.safe_load(entry.read_text())
        self.assertNotIn("rotating_server_suffix", row)
        entry.write_text(yaml.safe_dump(dict(row, rotating_server_suffix="edge.pool.invalid")))
        self.assertEqual(self.imports.preview({"source": sid})["matched"], 3)
        for suffix in ("pool.invalid", "*.edge.pool.invalid", "another.pool.invalid", True):
            entry.write_text(yaml.safe_dump(dict(row, rotating_server_suffix=suffix)))
            self.assertEqual(self.imports.preview({"source": sid})["matched"], 0)

    @patch("signalloft.subscriptions.download")
    def test_legacy_rotation_only_carries_verified_rows_and_failed_build_preserves_snapshot(self, download):
        make = self.rotating_node
        download.return_value = self.feed(make(i, 1) for i in range(4))
        sid = self.commit(self.preview(LINK), range(3), True)["source"]
        self.store.update(lambda s: s["selections"][sid].pop("excluded_names"))
        prior = self.store.load_source_cache(sid)
        prior.pop("rotation_evidence")
        self.store.save_source_cache(sid, prior)
        selection = self.store.state["selections"][sid]
        before = self.profile.read_bytes()
        download.return_value = self.feed(make(i, 2) for i in reversed(range(4)))
        view = self.imports.preview({"source": sid})
        self.assertEqual([n["match"] for n in view["nodes"]], ["ambiguous"] + ["retained"] * 3)
        with patch("signalloft.build.validate_profile_text", return_value=(False, "timeout")):
            self.refresh.refresh(only=sid)
        self.assertEqual(self.profile.read_bytes(), before)
        self.assertEqual(self.store.load_source_cache(sid), prior)
        self.assertEqual(self.store.state["selections"][sid], selection)
        self.refresh.refresh(only=sid)
        current = self.store.load_source_cache(sid)
        self.assertEqual([n["proxy"]["server"] for n in current["nodes"]],
                         [make(i, 2)["server"] for i in (2, 1, 0)])

    @patch("signalloft.subscriptions.download", return_value=(FIRST + "\n" + SECOND, {}))
    def test_editor_restores_cache_after_automatic_inclusion_and_rejects_ambiguous_rows(self, download):
        sid = self.commit(self.preview(LINK), future=True)["source"]
        download.return_value = (THIRD + "\n" + FIRST.replace("日本", "大阪") + "\n" + SECOND, {})
        self.refresh.refresh(only=sid)
        view = self.imports.preview({"source": sid})
        self.assertEqual((view["previous_count"], view["matched"]), (2, 2))
        self.assertEqual([n["selected"] for n in view["nodes"]], [True, True, False])
        download.return_value = (THIRD + "\n" + FIRST.replace("日本", "大阪").replace("one.invalid", "replacement.invalid"), {})
        view = self.imports.preview({"source": sid})
        self.assertEqual(view["nodes"][1]["match"], "ambiguous")
        self.assertFalse(view["nodes"][1]["selected"])
        download.return_value = (FIRST.replace("test-one", "aaa") + "\n" + FIRST.replace("test-one", "bbb"), {})
        view = self.imports.preview({"source": sid})
        self.assertEqual([n["match"] for n in view["nodes"]], ["ambiguous", "ambiguous"])
        self.assertFalse(any(n["selected"] for n in view["nodes"]))
        download.return_value = (FIRST, {})
        cache = self.store.load_source_cache(sid)
        cache["nodes"][0]["source_id"] = "foreign"
        self.store.save_source_cache(sid, cache)
        view = self.imports.preview({"source": sid})
        self.assertTrue(view["reselect"])
        self.assertFalse(view["nodes"][0]["selected"])

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_remove_inline_and_independent_sources_with_stale_preview_and_last_guard(self, download):
        sid = self.commit(self.preview(LINK))["source"]
        main = self.inline(sid)
        other = self.commit(self.preview(SECOND, "独立"))["source"]
        last = self.commit(self.preview(THIRD, "保留"))["source"]
        path = publication.source_path(self.cfg, other)
        path = path.rename(path.with_name("renamed.yml"))
        self.store.mark_served(self.store.state["profile_hash"])
        served = self.store.state["served_usage_index"]
        self.store.update(lambda state: state["alerts"].update({sid: {"alerted": True}}))
        old = self.refresh.remove(sid)
        view = self.imports.preview({"source": sid})
        download.reset_mock()
        self.assertEqual((old["nodes"], old["remaining"]), (1, 2))
        impact = self.refresh.remove(other)
        self.refresh.remove(other, impact["revision"])
        self.assertFalse(path.exists())
        self.assertFalse(self.store.source_cache_path(other).exists())
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.refresh.remove(sid, old["revision"])
        current = self.refresh.remove(sid)
        for _ in range(2):
            self.assertTrue(self.refresh.remove(sid, current["revision"])["removed"])
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.commit(view)
        self.assertFalse(self.cfg["sources"] or config.load_config(main)["sources"])
        self.assertEqual(yaml.safe_load(main.read_text())["extra"], "~/keep-this")
        self.assertEqual(set(self.store.state["sources"]), {last})
        self.assertEqual(set(self.store.state["selections"]), {last})
        self.assertNotIn(sid, self.store.state["alerts"])
        self.assertFalse(self.store.source_cache_path(sid).exists())
        self.assertEqual(self.store.state["served_usage_index"], served)
        self.assertNotIn(sid, self.store.state["usage_index"]["owners"].values())
        self.assertNotIn("one.invalid", self.profile.read_text())
        with self.assertRaisesRegex(ValueError, "添加其他"):
            self.refresh.remove(last, self.refresh.remove(last)["revision"])
        download.assert_not_called()

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_remove_recovers_config_cache_and_state_when_publication_fails(self, download):
        sid = self.commit(self.preview(LINK))["source"]
        main = self.inline(sid)
        self.commit(self.preview(SECOND, "保留"))
        cache = self.store.source_cache_path(sid)
        before = [p.read_bytes() for p in (main, cache, self.profile, self.store.path)]
        old = self.store.state
        impact = self.refresh.remove(sid)
        write = util.atomic_write_json

        def fail_state(path, *args, **kw):
            if path == self.store.path:
                raise OSError("storage")
            return write(path, *args, **kw)

        with patch.object(util, "atomic_write_json", side_effect=fail_state), self.assertRaises(OSError):
            self.refresh.remove(sid, impact["revision"])
        self.assertEqual(before, [p.read_bytes() for p in (main, cache, self.profile, self.store.path)])
        self.assertEqual(self.store.state, old)
        self.assertEqual(config.load_config(main)["sources"], self.cfg["sources"])
        self.assertFalse((self.root / ".publishing").exists())
        with patch("signalloft.build.validate_profile_text", return_value=(False, "timeout")), self.assertRaises(ValueError):
            self.refresh.remove(sid, impact["revision"])
        self.assertEqual(self.store.state, old)

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_batch_per_source_modes_and_no_fallback_on_invalid_content(self, download):
        request = self.registry(LINK, "https://other.invalid")
        request.update(mode="direct,proxy", modes={"1": "proxy"})
        self.imports.preview(request)
        self.assertEqual(dict(call.args for call in download.call_args_list),
                         {LINK: None, "https://other.invalid": self.cfg["fetch_proxy"]})
        download.reset_mock()
        download.return_value = ("not a subscription", {})
        with self.assertRaises(ValueError):
            self.imports.preview({"value": LINK})
        download.assert_called_once_with(LINK, None)


    def registry(self, *urls):
        root = self.root / "verge"
        root.mkdir(exist_ok=True)
        items = [dict(type="remote", name="示例", url=url, uid=str(i)) for i, url in enumerate(urls)]
        (root / "profiles.yaml").write_text(yaml.safe_dump({"items": items}))
        return {"uids": [item["uid"] for item in items], "mode": "direct"}

    @patch("signalloft.subscriptions.download")
    def test_verge_batch_is_one_preview_and_one_publication(self, download):
        body = self.registry(LINK, "https://second.invalid/key", "https://third.invalid/key", "https://four.invalid")
        download.return_value = (FIRST + "\n" + SECOND, {})
        view = self.imports.preview(body)
        self.assertEqual(view["labels"], ["示例", "示例 2", "示例 3", "示例 4"])
        self.assertEqual([n["source"] for n in view["nodes"]], [0, 0, 1, 1, 2, 2, 3, 3])
        self.assertTrue(all(n["selected"] for n in view["nodes"]))
        self.assertEqual(len(self.imports.sessions), 1)
        self.assertNotIn(".invalid", str(view))
        self.assertFalse(config.load_sources(self.cfg))
        with patch.object(publication, "publish", wraps=publication.publish) as publish:
            result = self.commit(view, (0, 3, 6, 7), True)
            self.assertEqual(self.commit(view, (0, 3, 6, 7), True), result)
            publish.assert_called_once()
        with self.assertRaisesRegex(ValueError, "已提交"):
            self.commit(view, (0,))
        self.assertEqual(download.call_count, 4)
        self.assertEqual(result["count"], 4)
        sources = {s["label"]: s["id"] for s in config.load_sources(self.cfg)}
        self.assertEqual(set(sources), {"示例", "示例 2", "示例 4"})
        self.assertEqual(set(result["sources"]), set(sources.values()))
        for label, count in [("示例", 1), ("示例 2", 1), ("示例 4", 2)]:
            policy = self.store.state["selections"][sources[label]]
            self.assertEqual(len(policy["include"]), count)
            self.assertEqual(len(policy["exclude"]), 2 - count)
        download.return_value = (FIRST + "\n" + SECOND + "\n" + THIRD, {})
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        self.assertEqual(self.store.state["profile"]["nodes"], 7)

    @patch("signalloft.subscriptions.download")
    def test_verge_preview_and_refresh_share_connection_identity(self, download):
        body = self.registry(LINK, "https://second.invalid/key")
        download.return_value = (
            "proxies:\n"
            "- {name: Alpha, type: socks5, server: Same.invalid, port: 443}\n"
            "- {name: Beta, type: socks5, server: same.invalid., port: 443}\n"
            "- {name: Gamma, type: socks5, server: same.invalid, port: 8443}\n", {}
        )
        view = self.imports.preview(dict(body, labels={"0": "自定名称"}))
        self.assertEqual(view["labels"], ["自定名称", "示例"])
        self.assertEqual([n["source"] for n in view["nodes"]], [0, 0, 1, 1])
        self.assertEqual([(s["source"], s["row"]) for s in view["skipped"]], [(0, 2), (1, 2)])
        result = self.commit(view, (0, 2), True)
        self.assertEqual(result["count"], 2)
        self.assertEqual({s["label"] for s in config.load_sources(self.cfg)}, set(view["labels"]))
        self.assertEqual(self.store.state["profile"]["nodes"], 2)
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        self.assertEqual(self.store.state["profile"]["nodes"], 2)
        self.assertEqual([p["server"] for p in yaml.safe_load(self.profile.read_text())["proxies"]], ["Same.invalid"] * 2)

    @patch("signalloft.subscriptions.download")
    def test_reject_invalid_partial_or_oversize_batch_before_saving(self, download):
        body = self.registry(LINK, LINK)
        for uids in ([], ["0", "0"], ["0", "1"], ["0", "missing"], ["0", {}], "01"):
            with self.subTest(uids=uids), self.assertRaises(ValueError):
                self.imports.preview(dict(body, uids=uids))
        with self.assertRaises(ValueError):
            self.imports.preview(dict(body, replace=True))
        download.assert_not_called()
        body = self.registry(LINK, "https://second.invalid/key")
        for labels in ([], {"absent": "来源"}, {"1": 42}, {"1": "bad|label"}):
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                self.imports.preview(dict(body, labels=labels))
        download.assert_not_called()
        download.side_effect = lambda url, _: (FIRST if url == LINK else "not a subscription", {})
        with self.assertRaisesRegex(ValueError, "第 2 个来源"):
            self.imports.preview(body)
        download.side_effect = None
        download.return_value = (FIRST, {})
        with patch("signalloft.importer.MAX_ROWS", 1), self.assertRaisesRegex(ValueError, "分批"):
            self.imports.preview(body)
        self.assertFalse(self.imports.sessions)
        self.assertFalse(config.load_sources(self.cfg))

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {}))
    def test_batch_write_failure_rolls_back_every_source_and_allows_retry(self, download):
        view = self.imports.preview(self.registry(LINK, "https://second.invalid/key"))
        link = os.link
        targets = []

        def fail_second(src, dest):
            targets.append(dest)
            if len(targets) == 2:
                raise OSError
            link(src, dest)

        with patch("signalloft.publication.os.link", side_effect=fail_second), self.assertRaises(OSError):
            self.commit(view, (0, 1))
        self.assertEqual(len(targets), 2)
        self.assertFalse(config.load_sources(self.cfg))
        self.assertFalse(list((self.root / "cache").glob("*.json")))
        self.assertFalse(self.profile.exists() or self.store.path.exists() or (self.root / ".publishing").exists())
        self.assertFalse(self.store.state["sources"])
        self.assertEqual(self.commit(view, (0, 1))["count"], 2)
        self.assertEqual(download.call_count, 2)

    @patch("signalloft.subscriptions.download", return_value=(FIRST + "\n" + SECOND, {}))
    def test_invalid_proxy_maps_to_selected_ref_even_when_source_order_changes(self, download):
        body = self.registry(LINK, "https://second.invalid/key")
        with patch("signalloft.importer.secrets.token_hex", side_effect=["bb", "aa"]):
            view = self.imports.preview(body)
        detail = 'level=error msg="proxy 2: ss private.invalid:1234 cipher: private unknown method"'
        with patch("signalloft.build.validate_profile_text", return_value=(False, detail)):
            with self.assertRaises(importer.InvalidSelection) as issue:
                self.commit(view, (3, 1, 2))
        self.assertEqual(issue.exception.ref, view["nodes"][1]["ref"])
        self.assertNotIn("private", str(issue.exception))
        self.assertFalse(config.load_sources(self.cfg))
        self.assertEqual(self.commit(view, (2, 3))["count"], 2)
        self.assertEqual(len(config.load_sources(self.cfg)), 1)

    @unittest.skipUnless(os.environ.get("SIGNALLOFT_TEST_BUNDLED_CORE"), "requires bundled Mihomo and GeoSite")
    def test_cold_import_missing_geosite_uses_bundled_categories_under_real_core(self):
        data = Path(self.cfg["clash"]["binary"]).parent.parent / "Resources/resources/geosite.dat"
        geo = data.read_bytes()
        for tag in (b"CATEGORY-STUN", b"CATEGORY-AI-CHAT-!CN"):
            self.assertIn(tag, geo)
            geo = geo.replace(tag, b"X" * len(tag))
        body = self.registry(LINK)
        active = self.root / "verge/geosite.dat"
        active.write_bytes(geo)
        with patch("signalloft.subscriptions.download", return_value=(FIRST + "\n" + SECOND, {})):
            self.commit(self.imports.preview({"uid": body["uids"][0], "mode": "direct"}), (0, 1), True)
        current = yaml.safe_load(self.profile.read_text())
        self.assertEqual(active.read_bytes(), geo)
        self.assertEqual(len(current["proxies"]), 2)
        self.assertIn("RULE-SET,signalloft-category-stun,⚡ 自动选择", current["rules"])
        self.assertIn("RULE-SET,signalloft-category-stun,REJECT", current["rules"])
        self.assertIn("RULE-SET,signalloft-category-ai-chat-non-cn,🤖 AI", current["rules"])
        dns = current["dns"]
        policy = dns["nameserver-policy"]
        for name in ("signalloft-category-stun", "signalloft-category-ai-chat-non-cn"):
            self.assertEqual(policy["rule-set:" + name], dns["nameserver"])
            self.assertTrue(current["rule-providers"][name]["payload"])
        self.assertEqual(list(policy)[-1], "geosite:cn")
        # With the compatible database restored, the next build goes back to native rules.
        active.unlink()
        self.assertTrue(self.refresh.refresh()["ok"])
        self.assertIn("GEOSITE,category-stun,REJECT", yaml.safe_load(self.profile.read_text())["rules"])

    @patch("signalloft.clash_api.request", return_value={})
    def test_preview_regions_match_published_names_groups_and_dashboard(self, get):
        view = self.preview(FIRST.replace("日本", "HK-01") + "\n" + SECOND.replace("美国", "🇯🇵美国"))
        self.commit(view, (0, 1))
        current = yaml.safe_load(self.profile.read_text())
        before = self.profile.read_bytes()
        rows = network.snapshot(self.cfg, self.store, include_system=False)["nodes"]
        expected = [("香港", "HK"), ("待确认", "")]
        for items in (view["nodes"], rows):
            self.assertEqual([(row["region"], row["country"]) for row in items], expected)
        self.assertEqual([row["name"] for row in rows], [item["name"] for item in current["proxies"]])
        self.assertEqual(rows[0]["area"], "香港")
        self.assertEqual(rows[0]["name"], "示例-香港|trojan|HK-01")
        self.assertEqual(rows[1]["area"], "其他")
        self.assertEqual(rows[1]["name"], "示例-待确认|trojan|🇯🇵美国")
        groups = {g["name"]: g["proxies"] for g in current["proxy-groups"]}
        self.assertIn(rows[0]["name"], groups["🇭🇰 香港"])
        self.assertEqual(groups["⚡ 香港自动选择"], [rows[0]["name"]])
        self.assertIn(rows[1]["name"], groups["🌍 其他地区"])
        self.assertNotIn("🇯🇵 日本", groups)
        self.assertNotIn("🇺🇸 美国", groups)
        self.assertNotIn("original_name", rows[0])
        self.assertNotIn("one.invalid", json.dumps(rows))
        self.assertEqual(self.profile.read_bytes(), before)

    @patch("signalloft.clash_api.request", return_value={})
    @patch("signalloft.subscriptions.download")
    def test_anytls_codes_end_to_end_and_remote_refresh(self, download, get):
        names = ["Download-02"] + [
            f"{kind}-{i:02d}" for kind, count in (
                ("US-Balancer", 8), ("TW-Balancer", 8), ("JP-Balancer", 8), ("US-Fixed", 3),
            ) for i in range(1, count + 1)
        ]
        download.return_value = ("\n".join(
            f"anytls://test-pass@node{i}.invalid:443#{name}" for i, name in enumerate(names)
        ), {})
        view = self.preview(LINK)
        self.commit(view, range(len(names)), True)
        published = self.profile.read_bytes()
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        self.assertEqual(self.profile.read_bytes(), published)
        doc = yaml.safe_load(published)
        groups = {g["name"]: g["proxies"] for g in doc["proxy-groups"]}
        rows = network.snapshot(self.cfg, self.store, include_system=False)["nodes"]
        regions = {"US": "美国", "TW": "台湾", "JP": "日本"}
        self.assertEqual(len(rows), len(names))
        for original, preview, row, proxy in zip(names, view["nodes"], rows, doc["proxies"], strict=True):
            code = original[:2] if original[:2] in regions else ""
            region = regions.get(code, "未知")
            group = regions.get(code, "其他")
            for item in (preview, row):
                self.assertEqual((item["region"], item["country"]), (region, code))
            self.assertEqual(row["area"], group)
            self.assertEqual(row["name"], f"示例-{region}|anytls|{original}")
            self.assertEqual(proxy["name"], row["name"])
            self.assertIn(row["name"], groups[f"⚡ {group}自动选择"])
            self.assertEqual(row["name"] in groups["🤖 AI"], code == "US")
            self.assertEqual(row["name"] in groups["🔍 Google"], code in ("US", "JP"))
        fixed = [n for region in ("美国", "日本", "新加坡")
                 for n in groups.get(f"⚡ {region}自动选择", [])]
        self.assertEqual(groups["🔍 Google"][-len(fixed):], fixed)
        self.assertEqual(self.store.state["profile"]["regions"], {"美国": 11, "日本": 8, "台湾": 8, "其他": 1})
        self.assertEqual(len(groups["⚡ 自动选择"]), 28)

    def test_cold_single_has_full_protection_and_mirrors(self):
        self.assertFalse(self.refresh.due())
        view = self.preview(
            "dns: {enable: false}\nproxies:\n- {name: 日本, type: trojan, server: one.invalid, port: 443, password: secret}\nrules: [MATCH,DIRECT]\n"
        )
        self.assertFalse(self.profile.exists())
        self.assertFalse(config.load_sources(self.cfg))
        self.assertNotIn("one.invalid", json.dumps(view))
        self.assertTrue(view["nodes"][0]["selected"])
        response = self.commit(view)
        self.assertEqual(response, self.commit(view))
        current = yaml.safe_load(self.profile.read_text())
        self.assertEqual(current["dns"], config.load_yaml(config.DEFAULT_BASE)["dns"])
        expected = config.load_yaml(config.DEFAULT_RULES)["rules"]
        expected.remove("{{SIGNALLOFT_PROXY_DOMAINS}}")
        self.assertEqual(current["rules"], expected)
        self.assertIn("GEOSITE,category-stun,REJECT", current["rules"])
        self.assertTrue(current["dns"]["respect-rules"])
        self.assertEqual(len(current["rule-providers"]), 4)
        for name, rule in current["rule-providers"].items():
            self.assertIn("127.0.0.1", rule["url"])
            self.assertGreater(
                rulesets.validate_ruleset(rulesets.available_ruleset(self.cfg, name).read_text())[0], 0
            )
        groups = {g["name"]: g for g in current["proxy-groups"]}
        self.assertIn("🚀 节点选择", groups["🤖 AI"]["proxies"])
        self.assertIn(current["proxies"][0]["name"], groups["🔍 Google"]["proxies"])
        self.assertNotIn("DIRECT", groups["⚡ 自动选择"]["proxies"])
        self.assertFalse(self.refresh.due())
        self.assertEqual(self.profile.stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.root / ".publishing").exists())

    def test_manual_only_keeps_confirmed_and_never_fetches(self):
        result = self.commit(self.preview(FIRST + "\n" + SECOND))
        src = config.load_sources(self.cfg)[0]
        self.assertEqual(src["id"], result["source"])
        self.assertNotIn("two.invalid", str(src))
        self.store.source_cache_path(src["id"]).unlink()
        with patch("signalloft.subscriptions.fetch") as fetch:
            self.assertTrue(self.refresh.refresh(force=True)["ok"])
            fetch.assert_not_called()
        self.assertNotIn("two.invalid", self.profile.read_text())
        self.assertIsNone(self.store.state["sources"][src["id"]]["next_refresh_at"])

    @patch("signalloft.clash_api.request", return_value={})
    def test_manual_override_is_shared_only_after_successful_publication(self, get):
        original = "Download-02"
        sid = self.commit(self.preview(FIRST.replace("日本", original)))["source"]
        path = publication.source_path(self.cfg, sid)
        src = config.load_yaml(path)
        src["region_overrides"] = {original: "jp"}
        path.write_text(yaml.safe_dump(src))
        preview = self.imports.preview({"source": sid})
        self.assertEqual(preview["nodes"][0]["region"], "日本")
        self.assertTrue(preview["nodes"][0]["selected"])
        def published():
            return network.snapshot(self.cfg, self.store, include_system=False)["nodes"][0]
        self.assertEqual(published()["region"], "未知")
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        row = published()
        self.assertEqual((row["region"], row["area"], row["country"]), ("日本", "日本", "JP"))
        self.assertEqual(row["name"], "示例-日本|trojan|Download-02")

    @patch("signalloft.subscriptions.download")
    def test_lock_selection_renames_reorder_and_loss(self, download):
        download.return_value = (FIRST + "\n" + SECOND, {})
        view = self.preview(LINK)
        self.assertTrue(view["future"])
        self.assertTrue(all(n["selected"] for n in view["nodes"]))
        self.assertNotIn("private-test", str(view))
        sid = self.commit(view)["source"]
        download.assert_called_once_with(LINK, None)
        download.return_value = (THIRD + "\n" + SECOND + "\n" + FIRST.replace("日本", "美国"), {})
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        self.assertEqual(self.store.state["sources"][sid]["nodes"], 1)
        self.assertIn("one.invalid", self.profile.read_text())
        old = self.profile.read_bytes()
        download.return_value = (SECOND, {})
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        self.assertEqual(self.profile.read_bytes(), old)
        self.assertTrue(self.store.state["sources"][sid]["stale"])
        other = self.imports.preview({"source": sid})
        self.assertEqual(other["missing"], 1)
        self.assertFalse(other["nodes"][0]["selected"])
        self.commit(other)
        self.assertIn("two.invalid", self.profile.read_text())

    @patch("signalloft.subscriptions.download")
    def test_exclude_and_auto_include(self, download):
        download.return_value = (FIRST + "\n" + SECOND, {})
        sid = self.commit(self.preview(LINK), future=True)["source"]
        download.return_value = (THIRD + "\n" + SECOND.replace("test-two", "test-other") + "\n" + FIRST, {})
        self.assertTrue(self.refresh.refresh(force=True)["ok"])
        self.assertEqual(self.store.state["sources"][sid]["nodes"], 2)
        self.assertNotIn("two.invalid", self.profile.read_text())

    @patch("signalloft.subscriptions.download")
    def test_preview_invalidated_by_refresh_of_only_its_source(self, download):
        download.return_value = (FIRST, {"subscription-userinfo": "download=50"})
        sid = self.commit(self.preview(LINK))["source"]
        other = self.commit(self.preview("https://other.invalid/sub", "其他"))["source"]
        view = self.imports.preview({"source": sid})
        download.return_value = (FIRST, {"subscription-userinfo": "download=90"})
        self.assertTrue(self.refresh.refresh(only=other)["ok"])
        self.commit(view)
        self.assertEqual(self.store.state["sources"][other]["usage"]["download"], 90)
        for header in ("download=90", "expire=1"):
            view = self.imports.preview({"source": sid})
            download.return_value = (FIRST, {"subscription-userinfo": header})
            self.assertTrue(self.refresh.refresh(only=sid)["ok"])
            with self.assertRaisesRegex(ValueError, "重新预览"):
                self.commit(view)
            info = self.store.state["sources"][sid]
            self.assertEqual(info["usage"]["download"], 90)
            self.assertEqual(info["stale"], header == "expire=1")

    @patch("signalloft.subscriptions.download", return_value=(FIRST, {"subscription-userinfo": "expire=4000000000"}))
    def test_expiry_rechecked_after_validation(self, download):
        view = self.preview(LINK)
        with patch("signalloft.refresh.time.time", return_value=4000000000), self.assertRaisesRegex(ValueError, "已过期"):
            self.commit(view)
        self.assertFalse(self.profile.exists())

    @patch("signalloft.subscriptions.download", return_value=(FIRST + "\n" + SECOND, {}))
    def test_key_rotation_requires_reselection_for_old_and_versioned_policies(self, download):
        sid = self.commit(self.preview(LINK), future=True)["source"]
        first = self.store.state["selections"][sid]
        self.store.update(lambda s: s["selections"][sid].pop("key_id"))
        self.assertTrue(self.refresh.refresh(only=sid)["ok"])
        self.assertEqual(first, self.store.state["selections"][sid])
        self.cfg["server"]["sub_token"] = "rotated"
        for legacy, future in [(False, True), (True, True), (False, False), (True, False)]:
            policy = dict(first, future=future)
            if legacy:
                del policy["key_id"]
            self.store.update(lambda s: s["selections"].update({sid: policy}))
            self.assertTrue(self.refresh.refresh(only=sid)["ok"])
            self.assertTrue(self.store.state["sources"][sid]["stale"])
            self.assertNotIn("two.invalid", self.profile.read_text())
            view = self.imports.preview({"source": sid})
            self.assertTrue(view["reselect"])
            self.assertFalse(view["future"] or any(n["selected"] for n in view["nodes"]))
        self.commit(view, (1,), future=True)
        self.assertNotIn("one.invalid", self.profile.read_text())
        self.assertNotEqual(self.store.state["selections"][sid]["key_id"], first["key_id"])

    @patch("signalloft.subscriptions.download")
    def test_collision_suffix_survives_reorder_and_changed_parameters_mark_version(self, download):
        second = SECOND.replace("美国", "日本")
        download.return_value = (FIRST + "\n" + second, {})
        sid = self.commit(self.preview(LINK), (0, 1), True)["source"]

        def mapping():
            return {p["server"]: p["name"] for p in yaml.safe_load(self.profile.read_text())["proxies"]}

        initial = mapping()
        download.return_value = (second + "\n" + FIRST, {})
        self.assertTrue(self.refresh.refresh(only=sid)["ok"])
        self.assertEqual(mapping(), initial)
        self.assertNotIn("SignalLoft-", self.profile.read_text())
        download.return_value = (FIRST + "\n" + second.replace("test-two", "test-renewed"), {})
        self.assertTrue(self.refresh.refresh(only=sid)["ok"])
        self.assertTrue(self.store.state["sources"][sid]["stale"])
        self.assertNotIn("SignalLoft-", self.profile.read_text())
        view = self.imports.preview({"source": sid})
        self.assertEqual([(n["match"], n["selected"]) for n in view["nodes"]],
                         [("retained", True), ("changed", False)])
        self.commit(view, (0, 1), True)
        self.assertIn("SignalLoft-", self.profile.read_text())
        previous = self.profile.read_bytes()
        self.assertTrue(self.refresh.refresh(only=sid)["ok"])
        self.assertEqual(self.profile.read_bytes(), previous)

    @patch("signalloft.subscriptions.download")
    def test_source_inventory_and_partial_skip_never_shrink_publication(self, download):
        download.return_value = (FIRST + "\n" + SECOND, {})
        sid = self.commit(self.preview(LINK), (0, 1), True)["source"]
        path = publication.source_path(self.cfg, sid)
        origin, previous = path.read_bytes(), self.profile.read_bytes()
        for invalid in (b"id: [", b"label: broken", None):
            if invalid:
                path.write_bytes(invalid)
            else:
                path.unlink()
            self.assertTrue(self.refresh.due())
            self.assertFalse(self.refresh.refresh(force=True)["ok"])
            self.assertFalse(self.refresh.due())
            with self.assertRaisesRegex(ValueError, "来源配置"):
                self.preview(THIRD)
            self.assertEqual(previous, self.profile.read_bytes())
            path.write_bytes(origin)
            self.assertTrue(self.refresh.due())
            self.assertTrue(self.refresh.refresh()["ok"])
        download.return_value = (FIRST + "\nunknown://unsupported", {})
        self.assertTrue(self.refresh.refresh(only=sid)["ok"])
        info = self.store.state["sources"][sid]
        self.assertTrue(info["stale"])
        self.assertEqual(info["candidate"]["skipped"], 1)
        self.assertEqual(info["nodes"], 2)
        self.assertEqual(previous, self.profile.read_bytes())
        self.commit(self.imports.preview({"source": sid}))
        self.assertEqual(self.store.state["sources"][sid]["nodes"], 1)

    def test_duplicate_and_explicit_removal(self):
        sid = self.commit(self.preview(FIRST))["source"]
        other = self.commit(self.preview(SECOND, "其他"))["source"]
        path = publication.source_path(self.cfg, sid)
        duplicate = path.with_suffix(".yml")
        duplicate.write_bytes(path.read_bytes())
        previous = self.profile.read_bytes()
        self.assertFalse(self.refresh.refresh()["ok"])
        self.assertEqual(self.profile.read_bytes(), previous)
        duplicate.unlink()
        path.unlink()
        self.assertFalse(self.refresh.refresh()["ok"])
        self.cfg["removed_source_ids"] = [sid]
        self.assertTrue(self.refresh.due())
        self.assertTrue(self.refresh.refresh()["ok"])
        self.assertEqual(self.store.state["profile"]["sources"], {other: 1})
        self.assertTrue(self.store.load_source_cache(sid))

    def test_source_edited_during_validation_rejects_import(self):
        sid = self.commit(self.preview(FIRST))["source"]
        path = publication.source_path(self.cfg, sid)
        view = self.preview(SECOND, "乙")
        previous = self.profile.read_bytes()

        def change(*args):
            doc = yaml.safe_load(path.read_text())
            path.write_text(yaml.safe_dump(dict(doc, label="变更")))
            return True, ""

        with patch("signalloft.build.validate_profile_text", side_effect=change), self.assertRaisesRegex(ValueError, "来源配置"):
            self.commit(view)
        self.assertEqual(previous, self.profile.read_bytes())
        self.assertEqual(len(config.load_sources(self.cfg)), 1)

    def test_tamper_expiry_conflict_and_writer_lock(self):
        a, b = self.preview(FIRST), self.preview(SECOND, "二")
        with self.assertRaises(ValueError):
            self.imports.commit(a["ticket"], [b["nodes"][0]["ref"]], False)
        with self.assertRaises(ValueError):
            self.commit(a, ())
        with self.refresh._lock, self.assertRaises(ValueError):
            self.commit(a)
        self.commit(a)
        with self.assertRaises(ValueError):
            self.commit(b)
        self.imports.sessions[b["ticket"]]["expires"] = 0
        with self.assertRaisesRegex(ValueError, "过期"):
            self.commit(b)
        with publication.writer(self.cfg), self.assertRaises(BlockingIOError), publication.writer(self.cfg):
            pass

    def test_publish_failures_preserve_previous_private_files(self):
        self.commit(self.preview(FIRST))
        old = self.profile.read_bytes(), self.store.path.read_bytes()
        view = self.preview(SECOND, "二")
        with patch("signalloft.build.validate_profile_text", return_value=(False, "private")):
            with self.assertRaises(formats.FormatError) as issue:
                self.commit(view)
            self.assertNotIn("private", str(issue.exception))
        with (
            patch("signalloft.build.dump_profile", return_value="文" * 1500000),
            self.assertRaisesRegex(ValueError, "4 MiB"),
        ):
            self.commit(view)
        write = util.atomic_write_json

        def fail_state(path, *args, **kwargs):
            if path == self.store.path:
                raise OSError
            write(path, *args, **kwargs)

        with patch("signalloft.util.atomic_write_json", side_effect=fail_state), self.assertRaises(OSError):
            self.commit(view)
        self.assertEqual(old, (self.profile.read_bytes(), self.store.path.read_bytes()))
        self.assertEqual(len(config.load_sources(self.cfg)), 1)
        self.assertEqual(len(list((self.root / "cache").glob("*.json"))), 1)
        self.assertNotIn("two.invalid", self.profile.read_text())
        self.commit(view)

    @patch("signalloft.subscriptions.download")
    def test_explicit_cli_replace_only_after_validation(self, download):
        download.return_value = (FIRST, {})
        body = {"id": "demo", "label": "演示", "value": LINK, "mode": "proxy,direct", "hours": 8}
        self.commit(self.imports.preview(body))
        download.return_value = (SECOND, {})
        body.update(value="https://another.invalid/sub", replace=True)
        view = self.imports.preview(body)
        with (
            patch("signalloft.build.validate_profile_text", return_value=(False, "invalid")),
            self.assertRaises(ValueError),
        ):
            self.commit(view)
        self.assertEqual(config.load_sources(self.cfg)[0]["url"], LINK)
        self.commit(view)
        self.assertEqual(config.load_sources(self.cfg)[0]["url"], body["value"])
        self.assertIn("two.invalid", self.profile.read_text())

    def test_recover_interrupted_publication_before_store_open(self):
        self.commit(self.preview(FIRST))
        original = self.profile.read_text()
        extra = publication.source_path(self.cfg, "legacy")
        extra.write_text("partial")
        util.atomic_write_json(self.root / ".publishing", {
            "source": str(extra), "source_hash": util.sha256_text("partial"), "files": {str(self.profile): original},
        })
        self.profile.write_text("partial")
        with publication.writer(self.cfg):
            self.assertEqual(self.profile.read_text(), original)
            self.assertFalse(extra.exists())
            self.assertFalse((self.root / ".publishing").exists())

    def test_recover_batch_only_removes_unchanged_new_files(self):
        files = [publication.source_path(self.cfg, sid) for sid in ("a", "b", "edited", "link", "absent")]
        files[0].parent.mkdir(exist_ok=True)
        doc = "label: example\n"
        for path in files[:2]:
            path.write_text(doc)
        files[2].write_bytes(b"\xff")
        target = self.root / "existing.yaml"
        target.write_text(doc)
        files[3].symlink_to(target)
        util.atomic_write_json(self.root / ".publishing", {
            "created": {str(p): util.sha256_text(doc) for p in files}, "files": {},
        })
        with publication.writer(self.cfg):
            self.assertFalse(any(p.exists() for p in files[:2]))
            self.assertEqual(files[2].read_bytes(), b"\xff")
            self.assertTrue(files[3].is_symlink())
            self.assertEqual(target.read_text(), doc)
            self.assertFalse((self.root / ".publishing").exists())

    def test_legacy_name_suffix_requires_exact_private_endpoint(self):
        setup = verge.Setup(self.cfg, self.store)
        name = "本机聚合"
        url = setup._url()
        old = url + "?" + urlencode({"name": name})
        for good in (url, old, url + "?name=" + name):
            self.assertTrue(setup._matches({"type": "remote", "url": good}, name))
        for bad in (
            old + "&other=x",
            old + "#fragment",
            url + "?name=other",
            old.replace("127.0.0.1", "localhost"),
            old.replace("/sub/", "/sub/wrong"),
            old.replace("7910", "7911"),
            url + "?key=other",
        ):
            self.assertFalse(setup._matches({"type": "remote", "url": bad}, name))
        self.assertFalse(setup._matches({"type": "local", "url": old}, name))

    def test_registry_dedup_and_evidence(self):
        self.commit(self.preview(FIRST))
        setup = verge.Setup(self.cfg, self.store)
        root = self.root / "verge"
        (root / "profiles").mkdir(parents=True)
        item = {"uid": "A", "type": "remote", "file": "A.yaml", "name": "本机聚合", "url": "https://other.invalid"}

        def registry(uid):
            (root / "profiles.yaml").write_text(yaml.safe_dump({"current": uid, "items": [item]}))

        with (
            patch("signalloft.verge.discover", return_value=(Path("/dummy.app"), "2.6")),
            patch("signalloft.verge.open_config") as send,
        ):
            registry("X")
            self.assertEqual(setup.action("connect", {})["stage"], "conflict")
            send.assert_not_called()
            (root / "profiles.yaml").unlink()
            for _ in range(2):
                self.assertEqual(setup.action("connect", {})["stage"], "sent")
            self.assertEqual(send.call_count, 1)
            item["url"] = send.call_args.args[2]
            registry("X")
            self.assertEqual(setup.action("connect", {})["stage"], "saved")
            registry("A")
            (root / "profiles/A.yaml").write_text("old")
            self.assertEqual(setup.action("status", {})["stage"], "outdated")
            (root / "profiles/A.yaml").write_bytes(self.profile.read_bytes())
            doc = yaml.safe_load(self.profile.read_text())
            with patch(
                "signalloft.clash_api.request",
                return_value={"proxies": {
                    **{p["name"]: {"type": p["type"]} for p in doc["proxies"]},
                    **{g["name"]: {"all": g["proxies"]} for g in doc["proxy-groups"]},
                }},
            ):
                self.assertEqual(setup.action("status", {})["stage"], "matched")
                item["url"] += "?" + urlencode({"name": item["name"]})
                registry("A")
                self.assertEqual(setup.action("connect", {})["stage"], "matched")
            self.assertNotIn(self.cfg["server"]["sub_token"], str(setup.action("status", {})))
            self.assertEqual(send.call_count, 1)


class InstallTest(unittest.TestCase):
    def test_official_stable_release_only(self):
        file = "Clash.Verge_2.6.0_aarch64.dmg"
        item = dict(
            name=file, size=3, browser_download_url=verge.OFFICIAL + "v2.6.0/" + file, digest="sha256:" + "a" * 64
        )
        release = dict(tag_name="v2.6.0", assets=[item])
        self.assertEqual(verge.asset(release, "aarch64")["size"], 3)
        for bad in (
            dict(release, prerelease=True),
            dict(release, assets=[dict(item, digest=None)]),
            dict(release, assets=[dict(item, browser_download_url="https://example.invalid/file")]),
        ):
            with self.assertRaises(ValueError):
                verge.asset(bad, "aarch64")

    def test_staging_checks_before_install_and_cleanup(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("signalloft.verge.official", return_value=io.BytesIO(b"abc")),
            patch("signalloft.verge.run") as run,
            patch("signalloft.verge.verified") as verify,
            patch("signalloft.verge.ctypes.CDLL") as lib,
        ):
            lib.return_value.renamex_np.return_value = 0
            item = dict(
                version="2.6.0",
                arch="aarch64",
                size=3,
                url="https://example.invalid",
                digest=hashlib.sha256(b"abc").hexdigest(),
            )
            target = verge.stage_install(item, Path(temp), lambda *args: None)
            self.assertEqual(target, Path(temp) / verge.APP)
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(run.call_args.args[1], "detach")
            lib.return_value.renamex_np.assert_called_once()
            self.assertFalse(list(Path(temp).iterdir()))

    def test_private_handoff_uses_stdin(self):
        with patch("signalloft.verge.run") as call:
            verge.open_config(Path("/Applications/Clash Verge.app"), "本机聚合", LINK)
        self.assertNotIn("private-test", str(call.call_args.args))
        self.assertIn("private-test", json.loads(call.call_args.kwargs["data"])["url"])

    def test_digest_failure_and_no_overwrite(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("signalloft.verge.official", return_value=io.BytesIO(b"abc")),
            patch("signalloft.verge.run") as call,
        ):
            item = dict(size=3, url="https://example.invalid", digest="0" * 64)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verge.stage_install(item, Path(temp), lambda *args: None)
            self.assertFalse(list(Path(temp).iterdir()))
            (Path(temp) / verge.APP).mkdir()
            with self.assertRaisesRegex(ValueError, "同名"):
                verge.stage_install(item, Path(temp), lambda *args: None)
            call.assert_not_called()
