import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

import yaml

from signalloft import reminders, usage_store, util
from signalloft.refresh import RefreshManager
from signalloft.regions import REGION_VERSION
from signalloft.server import Handler, make_server
from signalloft.state import StateStore

ROOT = Path(__file__).resolve().parent.parent


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        state_dir = Path(self.tmp.name)
        cfg = {
            "server": {"host": "127.0.0.1", "port": 0, "sub_token": "sub-secret", "ui_token": "ui-secret"},
            "sources": [{"id": "demo-b", "label": "示例乙", "url": "http://127.0.0.1:1/sub", "refresh_hours": 6, "fetch_order": ["direct"]}],
            "fetch_proxy": "http://127.0.0.1:1",
            "refresh_hours": 6,
            "clash": {"api": "http://127.0.0.1:1", "unix_socket": "", "secret": "x", "binary": "/nonexistent", "data_dir": "", "ai_group": "🤖 AI / Google"},
            "ai": {"preferred": None, "max_auto_multiplier": 1},
            "tg": {"enabled": False, "env_file": "/nonexistent"},
            "monitor": {"schedule": "09:00", "stale_hours": 20, "alert_repeat_hours": 24, "retry_delay_seconds": 0},
            "paths": {"rules": str(ROOT / "rules.yaml"), "base": str(ROOT / "base.yaml"), "state_dir": str(state_dir), "log": str(state_dir / "log"), "profile_name": "本机聚合"},
        }
        self.cfg = cfg
        self.store = StateStore(cfg)
        profile = "mode: rule\nproxies: []\nproxy-groups: []\nrules: []\n"
        state = {
            "version": 1,
            "region_version": REGION_VERSION,
            "generated_at": util.iso(),
            "profile_hash": util.sha256_text(profile),
            "sources": {
                "demo-b": {
                    "id": "demo-b", "label": "示例乙", "ok": True, "stale": False,
                    "last_attempt_at": util.iso(), "last_success_at": util.iso(), "nodes": 1,
                    "usage": {"upload": 1, "download": 2, "total": 10, "expire": 9999999999},
                    "next_refresh_at": "2099-01-01T00:00:00+08:00",
                }
            },
            "profile": {"nodes": 1, "groups": 1, "sources": {"demo-b": 1}},
            "clash": {"last_served_at": None, "last_served_hash": None},
            "check": {}, "alerts": {},
            "rules_mtime": (ROOT / "rules.yaml").stat().st_mtime_ns,
            "base_mtime": (ROOT / "base.yaml").stat().st_mtime_ns,
            "last_build_at": util.iso(), "last_error": "",
        }
        self.store.replace(state)
        (state_dir / "current.yaml").write_text(profile, encoding="utf-8")
        self.refresher = RefreshManager(cfg, self.store)
        self.server = make_server(cfg, self.store, self.refresher)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def test_status_tracks_split_groups_and_legacy_publication(self):
        def current(path):
            if path == "/version":
                return {"version": "local"}
            group = urllib.parse.unquote(path.removeprefix("/proxies/"))
            return {"now": selections[group]}

        for ai, google in (("🤖 AI", "🔍 Google"), ("🤖 AI / Google", "🤖 AI / Google")):
            selections = {ai: "US", google: "JP" if ai != google else "US"}
            self.store.update(lambda state: state.update(usage_index={
                "hash": state["profile_hash"], "groups": list(selections),
            }))
            with patch.object(self.server.app, "clash_get", side_effect=current) as fetch:
                status = self.server.app.status()
            self.assertEqual(status["ai"], {"group": ai, "now": "US"})
            self.assertEqual(status["google"], {"group": google, "now": selections[google]})
            self.assertEqual(fetch.call_count, 1 + len(selections))

    def get(self, path, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read().decode()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, dict(exc.headers), exc.read().decode()

    def post(self, path, headers=None, body=b"{}"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method="POST", headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.read().decode()

    @patch("signalloft.telegram.request")
    def test_telegram_setup_is_local_and_private(self, request):
        path = "/api/telegram/begin"
        token = "123456" + ":" + "dummy_value"
        req = {"revision": 0, "token": token, "dedicated": False}
        payload = json.dumps(req).encode()
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json",
                   "X-SignalLoft-Token": self.cfg["server"]["ui_token"]}
        self.assertEqual(self.get(path, headers)[0], 404)
        for key in headers:
            self.assertEqual(self.post(path, {k:v for k, v in headers.items() if k != key}, payload)[0], 403)
        for bad in ({"Host": "example.invalid"}, {"Origin": "https://example.invalid"},
                    {"Content-Type": "text/plain"}):
            self.assertEqual(self.post(path, {**headers, **bad}, payload)[0], 403)
        for bad in (b"[]", b" " * 4097, json.dumps({**req, "token": 1}).encode(),
                    json.dumps({**req, "extra": True}).encode()):
            self.assertEqual(self.post(path, headers, bad)[0], 400)
        request.assert_not_called()
        request.return_value = dict(is_bot=True, username="test_bot", id=123456)
        self.addCleanup(self.server.app.telegram.pairing.cancel)
        with self.assertLogs("signalloft", level="INFO") as logs:
            status, response = self.post(path, headers, payload)
        self.assertEqual(status, 200)
        draft = json.loads(response)
        self.assertEqual(draft["stage"], "manual")
        request.assert_called_once()
        for text in (response, str(logs.output), self.get("/api/status", headers)[2]):
            self.assertNotIn(token, text)
        self.assertNotIn(draft["session"], self.get("/api/status", headers)[2])

    @patch("signalloft.telegram.request")
    def test_contacts_require_local_ui_and_stay_out_of_status_and_logs(self, request):
        token = "123456" + ":" + "dummy_value"
        chat = "99184632"
        path = Path(self.tmp.name) / "tg.env"
        path.write_text(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_CHAT_ID={chat}\n")
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json",
                   "X-SignalLoft-Token": self.cfg["server"]["ui_token"]}
        self.assertIn("img-src 'self' data:", self.get("/")[1]["Content-Security-Policy"])
        proof = json.loads(self.get("/api/status", headers)[2])["reminders"]["testProof"]
        request.side_effect = [
            dict(id=int(chat), type="private", username="test_contact"), {"photos": []},
            dict(id=123456, is_bot=True, first_name="提醒", username="test_bot"), {"photos": []},
        ]
        with self.assertLogs("signalloft", level="INFO") as logs:
            for action, body in (("contacts", {"proof": proof}), ("profile", {"proof": proof, "index": 0}),
                                 ("bot", {"proof": proof})):
                route = "/api/telegram/" + action
                payload = json.dumps(body).encode()
                count = request.call_count
                self.assertEqual(self.get(route, headers)[0], 404)
                for key in headers:
                    self.assertEqual(self.post(route, {**headers, key: "invalid"}, payload)[0], 403)
                self.assertEqual(request.call_count, count)
                status, response = self.post(route, headers, payload)
                self.assertEqual(status, 200)
                if action == "bot":
                    self.assertEqual(json.loads(response)["bot"]["username"], "test_bot")
                    self.assertNotIn(chat, response)
                else:
                    self.assertIn(chat, response)
                self.assertNotIn(token, response)
            status, response = self.post("/api/telegram/contacts", headers, json.dumps({"proof": proof}).encode())
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(response)["people"][0]["username"], "test_contact")
            self.assertEqual(json.loads(response)["bot"]["username"], "test_bot")
            self.assertEqual(request.call_count, 4)
        for value in (token, chat, "test_contact", "test_bot"):
            self.assertNotIn(value, str(logs.output))
            self.assertNotIn(value, self.get("/api/status", headers)[2])

    def test_reset_rule_endpoint(self):
        path = Path(self.cfg["paths"]["state_dir"]) / "config.yaml"
        path.write_text(yaml.safe_dump({"server": self.cfg["server"], "sources": self.cfg["sources"]}))
        self.cfg["_config_path"] = str(path)
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json",
                   "X-SignalLoft-Token": self.cfg["server"]["ui_token"]}

        def source():
            return json.loads(self.get("/api/status", headers)[2])["sources"][0]

        old = source()
        self.assertEqual(old["reset_rule"], {"mode": "auto"})
        self.assertIsNone(old["reset_date"])

        def save(rule):
            body = dict(source=old["id"], revision=old["revision"], rule=rule)
            return self.post("/api/sources/reset", headers, json.dumps(body).encode())[0]

        rule = {"mode": "month", "day": 31}
        with self.refresher._lock:
            self.assertEqual(save(rule), 409)
        self.assertEqual(save(dict(rule, path="x")), 400)
        self.assertEqual(save(rule), 200)
        self.assertEqual(save({"mode": "never"}), 400)
        new = source()
        self.assertEqual(new["reset_rule"], rule)
        self.assertNotEqual(new["revision"], old["revision"])
        self.assertEqual(new["usage"], old["usage"])

    def test_refresh_receipt_and_source_actions_require_local_ui(self):
        auth = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"]}
        headers = {**auth, "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        body = json.dumps({"source": "demo-b"}).encode()
        for action in ("cached", "impact", "remove", "mode", "matching", "reset", "routes"):
            path = "/api/sources/" + action
            self.assertEqual(self.post(path, auth, body)[0], 403)
            self.assertEqual(self.post(path, {**headers, "Origin": "https://foreign.invalid"}, body)[0], 403)
            self.assertEqual(self.post(path, headers, b'{"source":"demo-b","path":"x"}')[0], 400)
        code, routes = self.post("/api/sources/routes", headers)
        self.assertEqual((code, json.loads(routes)), (200, {"ok": True, "nodes": []}))
        self.assertEqual(self.post("/api/sources/cached", headers, body)[0], 200)
        self.assertEqual(self.get("/api/refresh?ticket=missing")[0], 401)
        self.assertIsNone(json.loads(self.get("/api/refresh?ticket=missing", auth)[2])["job"])
        wait = threading.Event()
        self.addCleanup(wait.set)
        with patch.object(self.refresher, "_refresh_locked", side_effect=lambda *a: wait.wait(4) and {"ok": True}):
            code, result = self.post("/api/refresh", headers, body)
            self.assertEqual(code, 202)
            ticket = json.loads(result)["ticket"]
            code, repeat = self.post("/api/refresh", headers, body)
            self.assertEqual(json.loads(repeat)["ticket"], ticket)
            self.assertFalse(json.loads(repeat)["started"])
            self.assertEqual(self.post("/api/refresh", headers)[0], 409)
            url = "/api/refresh?ticket=" + ticket
            self.assertFalse(json.loads(self.get(url, auth)[2])["job"]["done"])
            wait.set()
            self.refresher._thread.join(5)
            self.assertTrue(json.loads(self.get(url, auth)[2])["job"]["done"])

    def test_health_and_auth(self):
        self.assertEqual(self.get("/healthz")[0], 200)
        self.assertEqual(self.get("/api/status")[0], 401)
        self.assertEqual(self.get("/api/status", {"X-SignalLoft-Token": "ui-secret"})[0], 200)
        self.assertEqual(self.get("/sub/bad/clash.yaml")[0], 404)

    def test_subscription_and_headers(self):
        status, headers, body = self.get("/sub/sub-secret/clash.yaml")
        self.assertEqual(status, 200)
        self.assertIn("subscription-userinfo", {k.lower() for k in headers})
        hours = int(headers["profile-update-interval"])
        self.assertEqual(hours, 1)
        self.assertEqual(hours * 60, self.server.app.status()["config"]["profile_update_minutes"])
        self.assertIn("mode: rule", body)

    def test_short_write_and_reset_are_not_complete(self):
        from unittest.mock import Mock
        handler = Mock()
        handler.wfile.write.side_effect = [BrokenPipeError(), ConnectionResetError(), 1]
        for _ in range(3):
            self.assertFalse(Handler._send_bytes(handler, 200, b"yaml", "text/yaml"))

    def test_broken_or_changed_profile_is_not_acknowledged(self):
        path = "/sub/sub-secret/clash.yaml"
        with patch.object(Handler, "_send_text", return_value=False), patch.object(self.store, "mark_served") as mark:
            with self.assertRaises(ConnectionError):
                self.get(path)
            mark.assert_not_called()
        for data in (b"mode: direct", b"x" * (4 * 1024 * 1024 + 1)):
            (Path(self.tmp.name) / "current.yaml").write_bytes(data)
            code, headers, body = self.get(path)
            self.assertEqual(code, 503)
            self.assertNotIn("direct", body)
            self.assertNotIn("subscription-userinfo", {k.lower() for k in headers})
        self.assertIsNone(self.store.state["clash"]["last_served_hash"])
        self.assertIn("校验失败", self.store.state["last_error"])

    def test_post_requires_token_and_valid_source(self):
        self.assertEqual(self.post("/api/refresh", body=b"{}")[0], 403)
        status, body = self.post("/api/refresh", {"X-SignalLoft-Token": "ui-secret", "Content-Type": "application/json"}, b'{"source":"nope"}')
        self.assertEqual(status, 400)
        self.assertIn("unknown source", body)

    @patch("signalloft.ip_sources.lookup")
    def test_quality_manual_and_authenticated(self, lookup):
        path = "/api/ip-quality"
        headers = {"X-SignalLoft-Token": "ui-secret", "Content-Type": "application/json"}
        payload = b'{"ip":"1.1.1.1"}'
        self.assertEqual(self.get(path, headers)[0], 404)
        self.assertEqual(self.post(path, body=payload)[0], 403)
        self.assertEqual(self.post(path, {**headers, "Origin": "https://other.invalid"}, payload)[0], 403)
        for invalid in [b"{}", b"[]", b"{", b" " * 129, b'{"ip":"127.0.0.1"}',
                        b'{"ip":"1.1.1.1","url":"https://example.org"}']:
            self.assertEqual(self.post(path, headers, invalid)[0], 400)
        lookup.assert_not_called()
        lookup.side_effect = lambda k, *args, port: {"state": "ok", "asns": [13335]} if k == "ripe" else {"state": "ok", "asn": 13335}
        status, body = self.post(path, headers, payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["report"]["ip"], "1.1.1.1")
        self.assertTrue(json.loads(self.post(path, headers, payload)[1])["report"]["cached"])
        self.assertEqual(lookup.call_count, 10)
        self.assertTrue(all(c.args[1:] == ("1.1.1.1", "") for c in lookup.call_args_list))
        self.assertTrue(all(c.kwargs == {"port": 7897} for c in lookup.call_args_list))

    @patch("signalloft.ip_services.daily_routes")
    def test_route_diagnostic_is_explicit_and_has_no_user_supplied_hosts(self, daily):
        path = "/api/diagnose"
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        payload = b'{"kind":"routes"}'
        self.assertEqual(self.post(path, body=payload)[0], 403)
        self.assertEqual(self.post(path, {**headers, "Origin": "https://other.invalid"}, payload)[0], 403)
        self.assertEqual(self.post(path, headers, b'{"kind":"routes","host":"other"}')[0], 400)
        daily.assert_not_called()
        daily.return_value = {"ok": True, "routes": [{"id": "gpt", "route": None}]}
        status, body = self.post(path, headers, payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), daily.return_value)
        daily.assert_called_once_with(self.cfg)

    @patch("signalloft.ip_sources.lookup")
    def test_history_is_authenticated_and_read_only(self, lookup):
        path = "/api/ip-history"
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        self.assertEqual(self.post(path, body=b'{}')[0], 403)
        self.assertEqual(self.post(path, {**headers, "Origin": "https://other.invalid"}, b'{}')[0], 403)
        for body in (b'[]', b'{"before":null}', b'{"before":1}', b'{"before":"bad"}', b'{"ip":"1.1.1.1"}'):
            self.assertEqual(self.post(path, headers, body)[0], 400)
        self.assertEqual(json.loads(self.post(path, headers, b'{}')[1])["entries"], [])
        lookup.return_value = {"state": "ok", "asns": [64496]}
        self.assertEqual(self.post("/api/ip-quality", headers, b'{"ip":"1.1.1.1"}')[0], 200)
        lookup.reset_mock()
        status, body = self.post(path, headers, b'{}')
        self.assertEqual(status, 200)
        row, = json.loads(body)["entries"]
        self.assertEqual((row["kind"], row["report"]["ip"]), ("manual", "1.1.1.1"))
        lookup.assert_not_called()

    def test_report_recall_auth_and_opaque_ids_only(self):
        path = "/api/ip-recall"
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        payload = json.dumps({"handles": ["a"*22]}).encode()
        self.assertEqual(self.post(path, body=payload)[0], 403)
        self.assertEqual(self.post(path, {**headers, "Origin": "https://other.invalid"}, payload)[0], 403)
        for handles in [None, [], [None], ["1.1.1.1"], ["x"*22]*2, ["y"*22]*129]:
            self.assertEqual(self.post(path, headers, json.dumps({"handles":handles}).encode())[0], 400)
        self.assertEqual(self.post(path, headers, b'{"ip":"1.1.1.1"}')[0], 400)
        self.assertEqual(json.loads(self.post(path, headers, payload)[1])["reports"], {})

    @patch("signalloft.ip_probe.observe")
    def test_preflight_accepts_only_fixed_service_ids_on_nodes(self, observe):
        from signalloft.ip_services import TARGETS
        auth = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        ref = "a" * 64
        node = {"kind": "node", "ref": ref}
        path = "/api/ip-observe"
        for fields in ({"kind": "web", "services": ["gpt"]}, {**node, "services": ["gpt"], "url": "bad"},
                       *({**node, "services": v} for v in ([], "gpt", None, ["gpt", "gpt"],
                         [{}], [42], ["http://bad.invalid/"], ["unknown"]))):
            self.assertEqual(self.post(path, auth, json.dumps(fields).encode())[0], 400)
        observe.assert_not_called()
        observe.return_value = {"echoes": [], "node_ref": ref}
        payload = json.dumps({**node, "services": list(TARGETS)}).encode()
        self.assertEqual(self.post(path, auth, payload)[0], 200)
        self.assertEqual(observe.call_args.args[1:], (ref, list(TARGETS)))

    @patch("signalloft.ip_probe.observe")
    def test_ip_observation_origin_and_binding(self, observe):
        path = "/api/ip-observe"
        auth = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        web = b'{"kind":"web"}'
        self.assertEqual(self.post(path, body=web)[0], 403)
        for header in [{"Origin": "https://other.invalid"}, {"Host": "other.invalid"}]:
            self.assertEqual(self.post(path, {**auth, **header}, web)[0], 403)
        for payload in [b'{"kind":"web","ref":""}', b'{"kind":"node","ref":"a"}',
                        b'{"kind":"node","url":"https://example.org"}', b'{"kind":"direct"}']:
            self.assertEqual(self.post(path, auth, payload)[0], 400)
        observe.assert_not_called()
        observe.return_value = {"echoes": [{"ip": "1.1.1.1"}], "node_ref": None}
        code, body = self.post(path, auth, web)
        self.assertEqual(code, 200)
        handle = json.loads(body)["observation"]["id"]
        self.assertEqual(observe.call_count, 1)
        with patch("signalloft.ip_sources.lookup") as source:
            for fields, code in [({"observation": handle}, 409), ({"source": "fake"}, 400),
                                 ({"source": None}, 400), ({"source": "ripe"}, 409)]:
                packet = json.dumps({"ip": "9.9.9.9", **fields}).encode()
                self.assertEqual(self.post("/api/ip-quality", auth, packet)[0], code)
            source.assert_not_called()

    def test_manual_probe_duplicate_cooldown_and_fields(self):
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        app = self.server.app
        with patch("signalloft.network.diagnose", return_value={"ok": True, "retry_after": 60}) as check:
            self.assertEqual(self.post("/api/diagnose", headers, b'{"kind":"yt","host":"other"}')[0], 400)
            self.assertEqual(self.post("/api/probe", headers, b'{"kind":"yt","node":null}')[0], 400)
            app.inflight.add((None, "yt"))
            self.assertEqual(self.post("/api/diagnose", headers, b'{"kind":"yt"}')[0], 409)
            app.inflight.clear()
            check.assert_not_called()
            self.assertEqual(self.post("/api/diagnose", headers, b'{"kind":"yt"}')[0], 200)
            code, data = self.post("/api/diagnose", headers, b'{"kind":"yt"}')
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(data)["skipped"])
            self.assertNotIn((None, "yt"), app.inflight)
            check.assert_called_once_with(self.cfg, "yt")

    def test_private_import_and_cold_mirrors(self):
        token = self.cfg["server"]["ui_token"]
        url = "/api/imports/preview"
        headers = {"X-SignalLoft-Token": token, "Content-Type": "application/json"}
        body = json.dumps({"mode": "direct", "value": "trojan://private-test@example.invalid:443#Japan"}).encode()
        self.assertEqual(self.post(url, headers, body)[0], 403)
        self.assertEqual(self.post(url, dict(headers, Origin="http://localhost:"+str(self.port)), body)[0], 403)
        headers["Origin"] = "http://127.0.0.1:" + str(self.port)
        status, response = self.post(url, headers, body)
        self.assertEqual(status, 200)
        self.assertNotIn("private-test", response)
        self.assertNotIn("example.invalid", response)
        view = json.loads(response)
        self.assertTrue(view["nodes"][0]["selected"])
        self.assertNotIn(view["ticket"], self.get("/api/status", headers)[2])
        self.assertEqual(self.post("/api/imports/discard", headers, json.dumps({"ticket":view["ticket"]}).encode())[0],200)
        self.assertFalse(self.server.app.imports.sessions)
        self.assertEqual(self.post("/api/setup/install", headers, b'{"offer":"fake"}')[0],400)
        self.assertEqual(self.post("/api/setup/connect", headers, b'{"url":"rejected"}')[0],400)
        self.assertNotIn("sub-secret", self.post("/api/setup/status", headers)[1])
        for name in ("ai-openai", "ai-claude", "ai-gemini", "ai-copilot"):
            self.assertEqual(self.get("/rulesets/wrong/"+name+".yaml")[0],404)
            status, _, content = self.get("/rulesets/sub-secret/"+name+".yaml")
            self.assertEqual(status,200)
            self.assertIn("payload:",content)
        self.assertEqual(self.get("/rulesets/sub-secret/not-a-mirror.yaml")[0],404)

    @patch("signalloft.subscriptions.download", return_value=("trojan://sample@server.invalid:443#Japan", {}))
    @patch("signalloft.importer.profiles")
    def test_multi_import_rejects_bad_ref_and_returns_only_safe_diagnostics(self, profiles, download):
        self.cfg["sources"] = []
        self.store.update(lambda s: s.update(profile={}, sources={}, profile_hash=None))
        profiles.return_value = {i: (i, f"https://{i}.invalid/private-test") for i in ("A", "B")}
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json",
                   "Origin": f"http://127.0.0.1:{self.port}"}

        def post(action, status, **data):
            code, raw = self.post("/api/imports/" + action, headers, json.dumps(data).encode())
            self.assertEqual(code, status)
            self.assertNotIn(".invalid", raw)
            self.assertNotIn("private-test", raw)
            return json.loads(raw)

        listing = post("profiles", 200)
        self.assertTrue(listing["batch"])
        self.assertEqual(len(listing["profiles"]), 2)
        view = post("preview", 200, uids=["A", "B"], mode="direct")
        refs = [n["ref"] for n in view["nodes"]]
        self.assertEqual(len(refs), 2)
        args = dict(ticket=view["ticket"], future=True)
        post("commit", 400, selected=[*refs, "unknown"], **args)
        with patch("signalloft.build.validate_profile_text", return_value=(False, 'proxy 0: private-test.invalid')):
            error = post("commit", 400, selected=refs, **args)
        self.assertIn(error["invalid_ref"], refs)
        self.assertFalse(post("profiles", 200)["profiles"][0]["imported"])
        with patch("signalloft.build.validate_profile_text", return_value=(True, "")):
            self.assertEqual(post("commit", 200, selected=refs, **args)["count"], 2)
        self.assertTrue(all(item["imported"] for item in post("profiles", 200)["profiles"]))
        self.assertEqual(download.call_count, 2)

    def test_signalloft_favicons_and_page_identity(self):
        code, _, page = self.get("/")
        self.assertEqual(code, 200)
        self.assertIn("SignalLoft · 观澜", page)
        self.assertIn('href="/static/brand/favicon.svg"', page)
        self.assertNotIn(self.cfg["server"]["sub_token"], page)
        for path in ("signal.svg", "favicon.svg"):
            code, headers, data = self.get("/static/brand/" + path)
            self.assertEqual(code, 200)
            self.assertEqual(headers["Content-Type"], "image/svg+xml")
            self.assertIn("<svg", data)
        for path, signature in (("/favicon.ico", bytes((0, 0, 1, 0, 3, 0))),
                                ("/static/brand/touch.png", bytes((137, 80, 78, 71)))):
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as response:
                self.assertTrue(response.headers["Content-Type"].startswith("image/"))
                self.assertTrue(response.read().startswith(signature))

    def test_local_panel_icons_are_served_as_svg(self):
        for path in ("flags/HK.svg", "flags/CH.svg", "brands/telegram.svg", "brands/netflix.svg"):
            code, headers, body = self.get("/static/icons/" + path)
            self.assertEqual(code, 200, path)
            self.assertEqual(headers["Content-Type"], "image/svg+xml")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertIn("<svg", body)
        self.assertEqual(self.get("/static/icons/flags/ZZ.svg")[0], 404)

    def test_local_brand_png_and_catalog(self):
        url = f"http://127.0.0.1:{self.port}/static/brand/touch.png"
        with urllib.request.urlopen(url, timeout=5) as resp:
            self.assertEqual(resp.headers["Content-Type"], "image/png")
            self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
            self.assertTrue(resp.read().startswith(b"\x89PNG\r\n\x1a\n"))
        code, _, data = self.get("/static/brand-catalog.js")
        self.assertEqual(code, 200)
        self.assertIn("workbuddy.ai", data)

    def test_dashboard_api_boundaries(self):
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        self.assertEqual(self.get("/", {"Host": "external.invalid"})[0], 403)
        self.assertEqual(self.get("/")[0], 200)
        for path in ("/api/network", "/api/network?system=none", "/api/system?view=home", "/api/connections"):
            self.assertEqual(self.get(path)[0], 401)
            self.assertEqual(self.get(path, {**headers, "Host": "external.invalid"})[0], 401)
        for path in ("/api/import", "/api/probe", "/api/diagnose"):
            self.assertEqual(self.post(path)[0], 403)
            self.assertEqual(self.post(path, {**headers, "Origin": "https://external.invalid"})[0], 403)
            self.assertEqual(self.post(path, headers, b'{"url":"https://example.org"}')[0], 400)
        with patch("signalloft.network.diagnose", return_value={"ok": True}) as check:
            self.assertEqual(self.post("/api/diagnose", headers, b'{"kind":"web"}')[0], 200)
            check.assert_called_once_with(self.cfg, "web")
        with self.server.app.import_lock:
            self.assertEqual(self.post("/api/import", headers,
                                       b'{"id":"aa","label":"B","profile":"demo"}')[0], 409)

    @patch("signalloft.clash_api.request", return_value=None)
    @patch("signalloft.network.local_network", return_value={"available": True})
    def test_dashboard_system_requests(self, local, get):
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"]}
        lite = json.loads(self.get("/api/network?system=none", headers)[2])
        self.assertIsNone(lite["system"])
        for query in ("", "view=usage", "view=home&view=exits", "view=home&command=foo"):
            self.assertEqual(self.get("/api/system?" + query, headers)[0], 400)
        local.assert_not_called()
        self.cfg["local"] = {"proxy_ports": [18080]}
        full = json.loads(self.get("/api/network", headers)[2])
        self.assertEqual(full, {**lite, "system": local.return_value})
        local.assert_called_once_with(proxy_ports=[18080])
        get.reset_mock()
        for view in ("home", "exits"):
            data = json.loads(self.get("/api/system?view=" + view, headers)[2])
            self.assertEqual(data["system"], full["system"])
            local.assert_called_with(view, proxy_ports=[18080])
        get.assert_not_called()

    def test_probe_pins_version_through_controller_round_trip(self):
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}

        def publish(host):
            text = f"proxies: [{{name: example, server: {host}}}]\n"
            version = util.sha256_text(text)
            with self.store.lock:
                (Path(self.tmp.name) / "current.yaml").write_text(text)
                self.store.replace({"profile_hash": version,
                                    "usage_index": {"hash": version, "owners": {"example": "one"}}})
            return version

        def send(**fields):
            body = {"node": "example", "kind": "latency", **fields}
            return self.post("/api/probe", headers, json.dumps(body).encode())

        version = publish("old.invalid")
        with patch("signalloft.clash_api.request", return_value=None) as get:
            network = json.loads(self.get("/api/network?system=none", headers)[2])
            self.assertEqual(network["profile_version"], version)
            get.reset_mock()
            for bad in (None, version[:12], 42, [], version.upper()):
                self.assertEqual(send(version=bad)[0], 400)
            self.assertEqual(send(version="0" * 64)[0], 412)
            get.assert_not_called()
            # A legacy client omitting the field still receives per-request validation.
            self.assertEqual(send()[0], 200)
            self.assertEqual(send(version=version)[0], 200)

            def controller(*args, **kwargs):
                publish("new.invalid")
                return {"id": "same"}

            get.side_effect = controller
            get.reset_mock()
            status, body = send(version=version)
            self.assertEqual(status, 412)
            self.assertEqual(get.call_count, 1)  # Never dispatch /delay after a stale lookup.
            self.assertNotIn("delay", json.loads(body))
            get.reset_mock()
            self.assertEqual(send(version=version)[0], 412)
            get.assert_not_called()
            self.assertFalse(self.server.app.inflight)

            version = publish("old.invalid")

            # Replace during the last controller read, after /delay was sent.
            def after_delay(*args, **kwargs):
                if get.call_count == 3:
                    publish("new.invalid")
                return {"delay": 42} if get.call_count == 2 else {"id": "same"}

            get.side_effect = after_delay
            self.assertEqual(send(version=version)[0], 412)
            self.assertEqual(get.call_count, 3)
            self.assertFalse(self.server.app.inflight)

    def test_app_icons_require_local_auth_and_only_lookup_paged_usage(self):
        service = self.server.app.usage
        service.settings = usage_store.initialize(service.path)
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"]}
        endpoint = "/api/usage/app-icons"
        self.assertEqual(self.get(endpoint)[0], 401)
        self.assertEqual(self.get(endpoint, {**headers, "Host": "example.org"})[0], 401)
        for suffix in ("?name=Muse", "?path=/Applications/Muse.app", "?by=site", "?scope=nic", "?limit=101"):
            self.assertEqual(self.get(endpoint + suffix, headers)[0], 400)
        with patch.object(service.icons, "lookup") as lookup:
            self.assertEqual(json.loads(self.get(endpoint, headers)[2])["icons"], {})
            lookup.assert_not_called()
        service.change("settings", {**service.settings, "apps": True})
        with patch("signalloft.usage.history.query", return_value={"rows": [
            {"name": "Muse"}, {"name": ""}, {"name": "@other"}
        ]}) as query, patch.object(service.icons, "lookup", return_value={"Muse": "png"}) as lookup:
            code, response, raw = self.get(endpoint + "?range=month&route=s%3Aa&offset=25&limit=25", headers)
            self.assertEqual((code, response["Cache-Control"]), (200, "no-store"))
            self.assertEqual(query.call_args.kwargs, dict(by="app", route="s:a", limit=25, offset=25))
            self.assertEqual(query.call_args.args[2:], ("month", "clash"))
            lookup.assert_called_once_with(["Muse"])
            self.assertEqual(json.loads(raw), {"ok": True, "icons": {"Muse": "png"}})

    def test_settings_are_local_same_origin_and_write_only(self):
        auth = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"]}
        origin = f"http://127.0.0.1:{self.port}"
        write = {**auth, "Origin": origin, "Content-Type": "application/json"}
        endpoint = "/api/settings/keys"
        data = {"source": "abuse", "key": "synthetic-private-input", "revision": "absent"}
        payload = json.dumps(data).encode()
        for name in ("keys", "resources", "privacy", "logs"):
            self.assertEqual(self.get("/api/settings/" + name)[0], 403)
        for headers in (auth, {**write, "Origin": "http://localhost:" + str(self.port)},
                        {**write, "Host": "example.invalid"}, {**write, "Content-Type": "text/plain"}):
            self.assertEqual(self.post(endpoint, headers, payload)[0], 403)
        for raw in (b"[]", payload * 100, json.dumps(dict(data, extra=1)).encode()):
            code, text = self.post(endpoint, write, raw)
            self.assertEqual(code, 400)
            self.assertNotIn(data["key"], text)
        self.assertEqual(self.get(endpoint + "?key=invalid", auth)[0], 400)
        code, text = self.post(endpoint, write, payload)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(text)["keys"]["abuse"]["state"], "configured")
        self.assertNotIn(data["key"], text)
        self.assertEqual(self.post(endpoint, write, payload)[0], 409)
        for path in (endpoint, "/api/status", "/api/settings/logs", "/api/settings/resources?refresh=1"):
            code, headers, text = self.get(path, auth)
            self.assertEqual(code, 200)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn(data["key"], text)

    @patch("signalloft.ip_sources.lookup", return_value={"state": "ok", "extra": "provider-detail"})
    def test_verify_saved_key_only_explicitly_with_current_revision(self, lookup):
        endpoint = "/api/settings/keys"
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Origin": f"http://127.0.0.1:{self.port}",
                   "Content-Type": "application/json"}
        save = {"source": "abuse", "revision": "absent", "key": "isolated-api-input"}
        code, text = self.post(endpoint, headers, json.dumps(save).encode())
        revision = json.loads(text)["keys"]["abuse"]["revision"]
        verify = {"source": "abuse", "revision": revision, "verify": True}
        payload = json.dumps(verify).encode()
        self.assertEqual(self.post(endpoint, {}, payload)[0], 403)
        for extra in ({"ip": "8.8.8.8"}, {"source": "other"}, {"key": save["key"]},
                      {"remove": True}, {"verify": 1}, {"verify": False}):
            self.assertEqual(self.post(endpoint, headers, json.dumps({**verify, **extra}).encode())[0], 400)
        for bad in ({"revision": "stale"}, {"source": "ipapi", "revision": "absent"}):
            self.assertEqual(self.post(endpoint, headers, json.dumps({**verify, **bad}).encode())[0], 409)
        lookup.assert_not_called()
        status, response = self.post(endpoint, headers, payload)
        self.assertEqual(status, 200)
        self.assertNotIn(save["key"], response)
        self.assertNotIn("provider-detail", response)
        self.assertIn("verified_at", json.loads(response)["keys"]["abuse"])
        self.assertEqual(json.loads(response), json.loads(self.get(endpoint, headers)[2]))
        lookup.assert_called_once_with("abuse", "1.1.1.1", save["key"], port=7897)

    @patch("signalloft.ip_sources.lookup", return_value={"state": "ok", "detail": "never-public"})
    def test_settings_source_checks_are_explicit_fixed_and_never_receive_a_key(self, lookup):
        path = "/api/settings/keys"
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Origin": f"http://127.0.0.1:{self.port}",
                   "Content-Type": "application/json"}
        check = {"source": "ipquery", "revision": "absent", "check": True}
        self.assertEqual(self.post(path, {}, json.dumps(check).encode())[0], 403)
        for extra in ({"source": "other"}, {"source": []}, {"check": 1}, {"ip": "8.8.8.8"},
                      {"url": "https://example.invalid"}, {"key": "private-value"}, {"verify": True}):
            self.assertEqual(self.post(path, headers, json.dumps({**check, **extra}).encode())[0], 400)
        initial = json.loads(self.get(path, headers)[2])
        self.assertEqual(set(initial["keys"]), {"ipapi", "proxycheck", "radar", "abuse"})
        public = {"ipquery", "ip2location", "ipfast", "layer3", "iplocate", "ripe", "rir"}
        self.assertEqual(set(initial["builtin"]), public)
        lookup.assert_not_called()
        for source in sorted(public | {"ipapi", "proxycheck"}):
            lookup.reset_mock()
            code, text = self.post(path, headers, json.dumps({**check, "source": source}).encode())
            self.assertEqual(code, 200)
            self.assertNotIn("never-public", text)
            info = json.loads(text)["builtin" if source in public else "keys"][source]
            self.assertEqual(info["last"], "ok")
            self.assertIn("checked_at", info)
            self.assertIn("elapsed_ms", info)
            self.assertNotIn("verified_at", info)
            lookup.assert_called_once_with(source, "1.1.1.1", "", port=7897)
        self.assertFalse(self.server.app.ip_quality.history.page()["entries"])
        lookup.reset_mock()
        save = {"source": "ipapi", "key": "synthetic-private-input", "revision": "absent"}
        code, text = self.post(path, headers, json.dumps(save).encode())
        self.assertEqual(code, 200)
        for revision in ("absent", json.loads(text)["keys"]["ipapi"]["revision"]):
            body = {**check, "source": "ipapi", "revision": revision}
            self.assertEqual(self.post(path, headers, json.dumps(body).encode())[0], 409)
        lookup.assert_not_called()

    def test_exit_settings_validate_origin_budget_and_stale_writes(self):
        path = "/api/settings/exits"
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Origin": f"http://127.0.0.1:{self.port}",
                   "Content-Type": "application/json"}
        old = json.loads(self.get(path, headers)[2])["updates"]
        self.assertEqual(old, {"auto": True, "batch": 5})
        data = {"expected": old, "settings": {"auto": False, "batch": 10}}
        payload = json.dumps(data).encode()
        self.assertEqual(self.post(path, {**headers, "Origin": "https://elsewhere.invalid"}, payload)[0], 403)
        self.assertEqual(self.post(path, headers, payload)[0], 200)
        self.assertEqual(self.post(path, headers, payload)[0], 409)
        self.assertEqual(self.post(path, {**headers, "Origin": "https://elsewhere.invalid"}, b'{"fast":[]}')[0], 403)
        for bad in ({"fast": True}, {"fast": ["unknown"]}, {"fast": [], "queue": []},
                    {"fast": ["a", "b", "c", "d"]}, {"queue": ["8.8.8.8"]}, {"queue": [], "url": "https://example.org"},
                    {**data, "settings": {"auto": 1, "batch": 5}}):
            self.assertEqual(self.post(path, headers, json.dumps(bad).encode())[0], 400)
        summary = json.loads(self.post("/api/ip-history", headers, b'{"basic":true}')[1])
        self.assertFalse(summary["summary"]["auto"])
        self.assertNotIn("entries", summary)

    def test_privacy_shared_with_usage_and_log_settings_reject_stale_writes(self):
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Origin": f"http://127.0.0.1:{self.port}",
                   "Content-Type": "application/json"}
        usage = self.server.app.usage
        usage.settings = usage_store.initialize(usage.path)
        path = "/api/settings/privacy"
        old = json.loads(self.get(path, headers)[2])["settings"]
        update = dict(old, apps=True, helper=True)
        body = json.dumps({"expected": old, "settings": update}).encode()
        self.assertEqual(self.post(path, headers, body)[0], 200)
        self.assertEqual(usage.preferences(), update)
        self.assertEqual(self.post(path, headers, body)[0], 409)
        self.assertEqual(self.post("/api/usage/settings", headers, json.dumps(old).encode())[0], 200)
        self.assertEqual(json.loads(self.get(path, headers)[2])["settings"], old)
        path = "/api/settings/logs"
        logs = json.loads(self.get(path, headers)[2])["logs"]
        self.assertEqual(logs["policy"], {"limit": 50, "level": "info", "days": 14})
        body = json.dumps({"revision": logs["revision"], "action": "save",
                           "policy": dict(logs["policy"], level="warning")}).encode()
        self.assertEqual(self.post(path, headers, body)[0], 200)
        self.assertEqual(self.post(path, headers, body)[0], 409)
        self.assertEqual(json.loads(self.get(path, headers)[2])["logs"]["policy"]["level"], "warning")

    def test_usage_apis_are_local_authenticated_and_bounded(self):
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        service = self.server.app.usage
        service.settings = usage_store.initialize(service.path)
        for url in ["/api/usage", "/api/usage/rank?by=app"]:
            self.assertEqual(self.get(url)[0], 401)
            self.assertEqual(self.get(url, {**headers, "Host": "other.invalid"})[0], 401)
            status, response, raw = self.get(url, headers)
            self.assertEqual((status, response["Cache-Control"]), (200, "no-store"))
            self.assertFalse(json.loads(raw)["settings"]["helper"])
        for suffix in ["?range=all", "?scope=wifi", "?range=day&range=week", "/rank?by=port",
                       "/rank?by=site&limit=101", "/rank?by=app&offset=-2", "/rank?by=node&scope=nic"]:
            self.assertEqual(self.get("/api/usage" + suffix, headers)[0], 400)
        for path in ("/api/usage/settings", "/api/usage/clear"):
            self.assertEqual(self.post(path)[0], 403)
            self.assertEqual(self.post(path, {**headers, "Origin": "https://other.invalid"})[0], 403)
            self.assertEqual(self.post(path, headers)[0], 400)
        settings = dict.fromkeys(usage_store.DEFAULTS, True)
        for args in ({**settings, "apps": False}, {**settings, "sites": 1}, {**settings, "unexpected": 1}):
            self.assertEqual(self.post("/api/usage/settings", headers, json.dumps(args).encode())[0], 400)
        self.assertEqual(self.post("/api/usage/settings", headers, json.dumps(settings).encode())[0], 200)
        self.assertEqual(json.loads(self.get("/api/usage?range=month", headers)[2])["settings"], settings)
        self.assertEqual(self.post("/api/usage/clear", headers, b'{"dimension":"site","confirm":false}')[0], 400)
        self.assertEqual(self.post("/api/usage/clear", headers, b'{"dimension":"site","confirm":true}')[0], 200)

    @patch("signalloft.telegram.send_private", return_value=("sent", 0))
    def test_reminder_api_revisions_privacy_and_explicit_test(self, send):
        headers = {"X-SignalLoft-Token": self.cfg["server"]["ui_token"], "Content-Type": "application/json"}
        base = "/api/reminders/"
        for action in ("settings", "test", "preview"):
            path = base + action
            self.assertEqual(self.get(path, headers)[0], 404)
            self.assertEqual(self.post(path)[0], 403)
            for wrong in ({"Origin": "https://other.invalid"}, {"Host": "external.invalid"}):
                self.assertEqual(self.post(path, {**headers, **wrong})[0], 403)
            for invalid in (b"{}", b"[]", b"{", b'{"confirm":1}', b"x" * 513):
                self.assertEqual(self.post(path, headers, invalid)[0], 400)
        body = json.dumps({"settings": {**reminders.DEFAULTS, "enabled": True}, "revision": 0}).encode()
        self.assertEqual(self.post(base + "settings", headers, body)[0], 409)
        env = Path(self.tmp.name) / "private"
        env.write_text("TELEGRAM_BOT_TOKEN=1111:mock_only\nTELEGRAM_CHAT_IDS=100001,100002\n")
        self.cfg["tg"] = {"env_file": str(env), "enabled": True}
        data = json.loads(self.get("/api/status", headers)[2])["reminders"]
        self.assertTrue(data["ready"])
        self.assertFalse(data["settings"]["enabled"])
        self.assertNotIn("mock_only", json.dumps(data))
        self.assertNotIn("100001", json.dumps(data))
        self.assertEqual(self.post(base + "preview", headers, body)[0], 200)
        self.assertEqual(self.post(base + "settings", headers, body)[0], 200)
        self.assertEqual(self.post(base + "settings", headers, body)[0], 409)
        self.assertEqual(self.post(base + "preview", headers, body)[0], 409)
        self.assertEqual(self.post(base + "test", headers, b'{"confirm":true,"chat":1}')[0], 400)
        send.assert_not_called()
        self.assertEqual(self.post(base + "test", headers, b'{"confirm":true}')[0], 200)
        self.assertEqual(self.post(base + "test", headers, b'{"confirm":true}')[0], 409)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.server.app.reminders.info()["last"], [None, None])

    def test_scheduled_and_ui_checks_cannot_overlap(self):
        with self.store.check_lock, patch("signalloft.monitor.run_check") as check:
            self.assertTrue(self.server.app.checking)
            self.assertFalse(self.server.app.check_async())
            check.assert_not_called()
        self.assertFalse(self.server.app.checking)

    @patch("signalloft.network.diagnose")
    def test_site_diagnostics_settings_custom_sites_and_manual_history(self, diagnose):
        token = self.cfg["server"]["ui_token"]
        headers = {"X-SignalLoft-Token": token, "Content-Type": "application/json",
                   "Origin": f"http://127.0.0.1:{self.port}"}
        path = "/api/site-diagnostics"
        self.assertEqual(self.get(path)[0], 401)
        status, _, raw = self.get(path, {"X-SignalLoft-Token": token})
        self.assertEqual(status, 200)
        initial = json.loads(raw)
        self.assertEqual(initial["settings"]["enabled"], True)
        self.assertEqual(initial["settings"]["interval_minutes"], 60)
        self.assertEqual(len(initial["sites"]), 18)
        self.assertEqual(initial["history"]["yt"], [])

        payload = lambda body: json.dumps(body).encode()
        self.assertEqual(self.post(path)[0], 403)
        self.assertEqual(self.post(path, {**headers, "Origin": "https://other.invalid"}, payload({}))[0], 403)
        for invalid in ({}, {"action": "settings", "enabled": 1, "interval_minutes": 60},
                        {"action": "settings", "enabled": True, "interval_minutes": 45},
                        {"action": "settings", "enabled": True, "interval_minutes": 60, "extra": 1},
                        {"action": "add", "name": "x", "url": "http://example.com", "auto": True},
                        {"action": "add", "name": "x", "url": "https://localhost", "auto": True},
                        {"action": "add", "name": "x", "url": "https://example.com", "auto": 1},
                        {"action": "remove", "id": "not-a-site"},
                        {"action": "unknown"}):
            with self.subTest(body=invalid):
                self.assertEqual(self.post(path, headers, payload(invalid))[0], 400)

        status, body = self.post(path, headers, payload(
            {"action": "settings", "enabled": False, "interval_minutes": 120}))
        self.assertEqual(status, 200)
        changed = json.loads(body)
        self.assertEqual((changed["settings"]["enabled"], changed["settings"]["interval_minutes"],
                          changed["settings"]["next_at"]), (False, 120, None))
        self.assertEqual(self.post(path, headers, payload(
            {"action": "settings", "enabled": True, "interval_minutes": 60}))[0], 200)

        status, body = self.post(path, headers, payload(
            {"action": "add", "name": "Notion", "url": "https://notion.so/", "auto": True}))
        self.assertEqual(status, 200)
        added = json.loads(body)
        site = next(row for row in added["sites"] if row.get("custom"))
        self.assertEqual((site["name"], site["host"], site["group"], site["auto"]),
                         ("Notion", "notion.so", "自选网站", True))
        self.assertEqual(added["history"][site["id"]], [])
        self.assertEqual(self.post(path, headers, payload(
            {"action": "add", "name": "重复", "url": "notion.so", "auto": True}))[0], 400)
        self.assertEqual(self.post(path, headers, payload(
            {"action": "set_auto", "id": site["id"], "auto": False}))[0], 200)
        self.assertEqual(self.post(path, headers, payload(
            {"action": "remove", "id": site["id"]}))[0], 200)
        self.assertNotIn(site["id"], self.get(path, {"X-SignalLoft-Token": token})[2])

        diagnose.return_value = {"ok": True, "available": True, "state": "normal", "status": 200,
                                 "stage": "headers", "elapsed": 12, "route": None,
                                 "checked_at": util.iso(), "retry_after": 0}
        status, body = self.post("/api/diagnose", {
            "X-SignalLoft-Token": token, "Content-Type": "application/json"}, b'{"kind":"yt"}')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["trigger"], "manual")
        after = json.loads(self.get(path, {"X-SignalLoft-Token": token})[2])
        self.assertEqual(after["history"]["yt"][-1]["trigger"], "manual")
        diagnose.assert_called_once_with(self.cfg, "yt")



if __name__ == "__main__":
    unittest.main()
