"""Telegram onboarding contracts. All Bot API calls are intercepted in memory."""

import datetime as dt
import json
import re
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from signalloft import monitor, reminders, telegram, tg_channel, tg_profiles, util
from signalloft.refresh import RefreshManager
from signalloft.state import StateStore
from signalloft.tg_pairing import PairError
from signalloft.tg_settings import Settings


class TelegramTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.token = "123456" + ":" + "fixture"
        self.source = dict(id="source", label="例子", refresh_hours=6, url="https://example.invalid/")
        self.cfg = {
            "paths": {"state_dir": tmp.name},
            "server": {"ui_token": "test-only"},
            "sources": [self.source],
            "monitor": {"alert_repeat_hours": 24},
            "tg": {"enabled": False},
        }
        self.store = StateStore(self.cfg)
        self.svc = reminders.Reminders(self.cfg, self.store)
        self.svc.initialize()
        self.api = Settings(self.svc)
        self.addCleanup(self.api.pairing.cancel)
        self.called = []
        self.sent = []
        self.queue = []
        self.hook = ""
        self.chat = "21345678"
        self.clock = 1000
        self.enterContext(patch("signalloft.tg_pairing.time.monotonic", side_effect=lambda: self.clock))
        self.enterContext(patch.object(telegram, "request", side_effect=self.fake))
        self.enterContext(patch("signalloft.tg_pairing.secrets.randbelow", return_value=175))

    def fake(self, token, method, data, proxy):
        self.called.append(method)
        if method == "getMe":
            return dict(id=int(token.split(":")[0]), is_bot=True, username="signalloft_test_bot")
        if method == "getWebhookInfo":
            return {"url": self.hook}
        if method == "getUpdates":
            self.assertEqual(data, {"timeout": 3, "limit": 100})
            if isinstance(self.queue, Exception):
                raise self.queue
            return self.queue
        if method == "getChat":
            return dict(id=int(data["chat_id"]), type="private", first_name="小林")
        if method == "sendMessage":
            self.sent.append(data)
            return {}
        self.fail(method)

    def action(self, action, **kwargs):
        return self.api.action(action, {"revision": self.svc.info()["revision"], **kwargs})

    def begin(self, dedicated=False, add=False):
        body = {"add": True} if add else {"token": self.token, "dedicated": dedicated}
        result = self.action("begin", **body)
        self.session = result["session"]
        self.assertNotIn(self.token, json.dumps(result))
        return result

    def step(self, action, **kwargs):
        return self.api.action(action, dict(session=self.session, **kwargs))

    def verify(self):
        result = self.step("challenge", confirm=True)
        pin = re.search(r"\d{6}", self.sent[-1]["text"])[0]
        self.assertNotIn(pin, json.dumps(result))
        self.assertNotIn("例子", self.sent[-1]["text"])
        return self.step("verify", pin=pin)

    def plan(self, **kwargs):
        values = dict(
            session=self.session,
            refresh=False,
            google=False,
            resume=False,
            settings={**reminders.DEFAULTS, "enabled": True},
        )
        values.update(kwargs)
        return values

    def save(self, **kwargs):
        plan = self.plan(**kwargs)
        preview = self.action("preview", **plan)
        return self.action("save", proof=preview["proof"], **plan)["reminders"]

    def connect(self):
        self.begin()
        self.step("recipient", chat=self.chat)
        self.verify()
        return self.save()

    def test_private_nonce_and_challenge_are_both_required(self):
        link = self.begin(dedicated=True)
        self.assertTrue(link["qr"])
        param = link["url"].split("=")[1]
        msg = {
            "text": "/start " + param,
            "chat": {"id": int(self.chat), "type": "private", "first_name": "小林"},
            "from": {"id": int(self.chat), "is_bot": False},
        }
        self.queue = [
            {"message": {**msg, **extra}}
            for extra in (
                {"forward_origin": {}},
                {"via_bot": {}},
                {"text": "/start old"},
                {"chat": {"type": "group", "id": -12}},
                {"from": {"is_bot": False, "id": 12}},
                {"from": {"id": int(self.chat), "is_bot": True}},
            )
        ]
        self.assertEqual(self.step("poll")["stage"], "waiting")
        self.queue.append({"message": msg})
        candidate = self.step("poll")
        self.assertEqual(candidate["person"], {"name": "小林", "suffix": "5678"})
        self.assertNotIn(self.chat, json.dumps(candidate))
        self.assertEqual(self.sent, [])
        with self.assertRaises(reminders.Conflict):
            self.action("preview", **self.plan())
        self.verify()
        with self.assertRaises(PairError):
            self.step("verify", pin="000175")
        self.assertFalse(self.svc.info()["ready"])
        self.assertFalse((self.root / ".telegram-private").exists())
        state = self.save()
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(state["ready"])
        self.assertFalse(state["channel"]["google"])
        self.assertFalse(state["channel"]["refresh"])
        with self.assertRaises(PairError):
            self.step("poll")

    def test_webhook_or_busy_or_backlog_does_not_consume_updates(self):
        self.hook = "https://webhook.invalid"
        self.assertEqual(self.begin(True)["stage"], "webhook")
        with self.assertRaises(PairError):
            self.step("link")
        self.assertEqual(self.called, ["getMe", "getWebhookInfo"])
        self.hook = ""
        for queue in (telegram.BotError(409), [{}] * 100):
            self.queue = queue
            self.begin(True)
            self.assertEqual(self.step("poll")["stage"], "conflict")
            self.assertFalse(self.step("manual")["dedicated"])
        self.assertNotIn("deleteWebhook", self.called)
        self.assertEqual(self.sent, [])

    def test_reuse_limits_cancel_and_expiration(self):
        self.begin()
        for value in (-42, "-42", True, "0", "00123", "@user", str(2**52)):
            with self.assertRaises(PairError):
                self.step("recipient", chat=value)
        self.step("recipient", chat=self.chat)
        self.assertEqual(self.called, ["getMe", "getChat"])
        with self.assertRaises(ValueError):
            self.step("challenge", confirm=1)
        self.step("challenge", confirm=True)
        with self.assertRaises(PairError):
            self.step("challenge", confirm=True)
        for _ in range(5):
            with self.assertRaises(PairError):
                self.step("verify", pin="111111")
        with self.assertRaises(PairError):
            self.step("verify", pin="000175")
        self.clock += 61
        self.step("challenge", confirm=True)
        self.clock += 300
        with self.assertRaises(PairError):
            self.step("verify", pin="000175")
        self.step("cancel")
        self.assertIsNone(self.api.pairing.draft)
        self.begin(True)
        self.clock += 300
        self.assertEqual(self.step("poll")["stage"], "expired")
        self.clock += 300
        with self.assertRaises(PairError):
            self.step("link")

    def test_unknown_confirmation_does_not_replay(self):
        self.begin()
        self.step("recipient", chat=self.chat)
        with patch.object(telegram, "request", side_effect=telegram.BotError(uncertain=True)) as req:
            self.assertEqual(self.step("challenge", confirm=True)["stage"], "unknown")
            self.step("verify", pin="000175")
            self.assertEqual(req.call_count, 1)

    def test_preview_must_match_actual_send_and_version(self):
        self.begin()
        self.step("recipient", chat=self.chat)
        self.verify()
        plan = self.plan()
        preview = self.action("preview", **plan)
        self.assertEqual(preview["counts"], [0])
        self.store.update(
            lambda s: s["sources"].update(
                source=dict(ok=True, last_success_at=util.iso(), usage=dict(upload=0, download=98, total=100))
            )
        )
        with self.assertRaises(reminders.Conflict):
            self.action("save", proof=preview["proof"], **plan)
        self.assertEqual(self.action("preview", **plan)["counts"], [1])
        self.save()
        with self.assertRaises(reminders.Conflict):
            self.action("disconnect", revision=0, confirm=True)
        self.action("pause", confirm=True)
        self.session = ""
        self.assertFalse(self.svc.channel()[1])
        self.assertEqual(self.action("preview", **self.plan())["counts"], [])
        self.assertEqual(self.action("preview", **self.plan(resume=True))["counts"], [1])
        self.save(resume=True)
        self.svc.check(RefreshManager(self.cfg, self.store))
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.action("preview", **self.plan())["counts"], [0])

    def test_private_file_restart_and_disconnect(self):
        state = self.connect()
        directory = tg_channel.directory(self.cfg)
        (secret,) = directory.iterdir()
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
        svc = reminders.Reminders(self.cfg, self.store)
        svc.initialize()
        self.assertEqual(state["channel"], svc.info()["channel"])
        for v in (self.chat, self.token):
            self.assertNotIn(v, json.dumps(state))
            self.assertNotIn(v.encode(), self.svc.path.read_bytes())
        secret.chmod(0o644)
        self.assertTrue(svc.info()["channel"]["broken"])
        self.assertFalse(svc.channel()[1])
        secret.chmod(0o600)
        self.action("disconnect", confirm=True)
        self.assertFalse(secret.exists())
        self.assertFalse(self.svc.info()["ready"])

    def test_failed_publish_removes_only_uncommitted_credentials(self):
        self.connect()
        folder = tg_channel.directory(self.cfg)
        (original,) = folder.iterdir()
        self.clock += 61
        self.token = "654321" + ":" + "new"
        self.begin()
        self.step("recipient", chat="21345679")
        self.verify()
        with patch("signalloft.tg_channel.os.fsync", side_effect=OSError):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual(list(folder.iterdir()), [original])
        self.assertEqual(self.svc.info()["channel"]["people"][0]["suffix"], "5678")
        self.save()
        self.assertFalse(original.exists())

    def test_second_target_dedup_remove_and_failed_only(self):
        self.connect()
        self.clock += 61
        self.begin(add=True)
        with self.assertRaises(PairError):
            self.step("recipient", chat=self.chat)
        self.step("recipient", chat="13572468")
        self.verify()
        self.save()
        with patch.object(
            telegram, "send_private", side_effect=[("unknown", 0), ("failed", 0), ("sent", 0)]
        ) as send:
            self.assertEqual(
                self.action("test", confirm=True, proof=self.svc.info()["testProof"], failedOnly=False)[
                    "results"
                ],
                ["unknown", "failed"],
            )
            with self.assertRaises(reminders.Conflict):
                self.action("test", confirm=True, proof=self.svc.info()["testProof"], failedOnly=True)
            with closing(self.svc.connect()) as db, db:
                db.execute("UPDATE reminder_config SET test_at=0")
            self.assertEqual(
                self.action("test", confirm=True, proof=self.svc.info()["testProof"], failedOnly=True)[
                    "results"
                ],
                ["unknown", "sent"],
            )
            self.assertEqual(send.call_args.args[1], "13572468")
        self.action("remove", confirm=True, index=0)
        self.assertEqual(list(self.svc.channel()[1].values()), ["13572468"])
        with self.assertRaises(ValueError):
            self.action("remove", confirm=True, index=0)

    def test_unchanged_token_revalidation_keeps_reference_and_rotation_preserves_recipient(self):
        self.connect()
        folder = tg_channel.directory(self.cfg)
        (original,) = folder.iterdir()
        self.clock += 61
        self.assertEqual(self.begin()["stage"], "candidate")
        self.verify()
        self.assertTrue(self.save()["ready"])
        self.assertEqual(list(folder.iterdir()), [original])
        self.clock += 61
        self.token += "_rotated"
        self.begin()
        self.verify()
        self.save()
        self.assertFalse(original.exists())
        self.assertEqual(self.svc.channel()[0], self.token)
        self.assertEqual(list(self.svc.channel()[1].values()), [self.chat])
        with self.assertRaises(reminders.Conflict):
            self.svc.change("test", {"confirm": True})

    def test_managed_contact_profile_is_optional_and_uses_configured_proxy(self):
        bound = self.connect()
        proof = bound["testProof"]
        self.called.clear()
        initial = self.api.action("contacts", {"proof": proof})
        self.assertEqual(initial["people"], [{"id": self.chat, "name": "小林", "username": "",
                                             "avatar": "", "refresh": True}])
        self.assertEqual(initial["bot"]["username"], "signalloft_test_bot")
        self.assertTrue(initial["bot"]["refresh"])
        for invalid in (-1, 1, True, "0", self.chat):
            with self.assertRaises(ValueError):
                self.api.action("profile", {"proof": proof, "index": invalid})
        with self.assertRaises(ValueError):
            self.api.action("profile", {"proof": proof, "index": 0, "chat": self.chat})
        self.assertFalse(self.called)
        proxy = self.cfg["fetch_proxy"] = "http://127.0.0.1:1"
        data = dict(id=int(self.chat), type="private", first_name="林🌿\n", last_name="晓\u202e",
                    username="linxiao", photo={"small_file_id": "small"})
        with patch.object(telegram, "request", side_effect=[data, {"file_path": "photos/a.jpg"}]) as bot, \
                patch.object(telegram, "_connection") as download:
            response = download.return_value.getresponse.return_value
            response.status, response.read.return_value = 200, b"\xff\xd8\xff"
            person = self.api.action("profile", {"proof": proof, "index": 0})["person"]
            self.assertEqual(person, dict(id=self.chat, name="林🌿 晓", username="linxiao",
                                          avatar="data:image/jpeg;base64,/9j/"))
            self.assertEqual([c.args[1:] for c in bot.call_args_list],
                             [("getChat", {"chat_id": self.chat}, proxy), ("getFile", {"file_id": "small"}, proxy)])
            download.assert_called_once_with(proxy)
            download.return_value.request.assert_called_once_with("GET", f"/file/bot{self.token}/photos/a.jpg")
            download.return_value.close.assert_called_once()
        self.assertEqual(self.svc.info(), bound)
        self.assertNotIn(self.chat, json.dumps(self.svc.info()))
        self.assertEqual(self.api.action("contacts", {"proof": proof})["people"], [person])
        self.action("disconnect", confirm=True)
        with closing(self.svc.connect()) as db:
            self.assertFalse(db.execute("SELECT 1 FROM telegram_profile_cache").fetchall())
        with self.assertRaises(reminders.Conflict):
            self.api.action("contacts", {"proof": proof})

    def test_external_reorder_during_lookup_rejects_stale_profile_even_with_same_suffix(self):
        path = self.root / "legacy"
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        second = "76545678"
        prefix = f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_IDS="
        path.write_text(prefix + self.chat + "," + second)
        proof = self.svc.info()["testProof"]
        self.assertEqual([p["id"] for p in self.api.action("contacts", {"proof": proof})["people"]],
                         [self.chat, second])

        def swap(token, cid, proxy):
            self.assertEqual(cid, second)
            path.write_text(prefix + second + "," + self.chat)
            return {"id": cid}

        with patch.object(telegram, "profile", side_effect=swap):
            with self.assertRaises(reminders.Conflict):
                self.api.action("profile", {"proof": proof, "index": 1})
        with self.assertRaises(reminders.Conflict):
            self.api.action("profile", {"proof": proof, "index": 0})
        path.write_text(prefix + "-12345")
        with self.assertRaises(reminders.Conflict):
            self.api.action("contacts", {"proof": self.svc.info()["testProof"]})
        self.assertFalse(self.called)

    def test_profile_rejects_other_chats_and_preserves_name_on_missing_or_unsafe_photo(self):
        chat = dict(id=int(self.chat), type="private", first_name="林")
        for invalid in ({"id": 2}, {"type": "group"}, {"is_bot": True}):
            with patch.object(telegram, "request", return_value={**chat, **invalid}) as bot:
                with self.assertRaises(telegram.BotError):
                    telegram.profile(self.token, self.chat, None)
                bot.assert_called_once()
        photos = {"photos": [[{"width": 640, "file_id": "big"}, {"width": 160, "file_id": "small"}]]}
        for photo, file, raw in (
            ({"photos": []}, None, None),
            (telegram.BotError(403), None, None),
            (photos, {"file_path": "../a.jpg"}, None),
            (photos, {"file_path": "a.jpg", "file_size": 10**7}, None),
            (photos, {"file_path": "a.jpg"}, b"\xff\xd8\xff" + b"x" * telegram._AVATAR_LIMIT),
            (photos, {"file_path": "a.jpg"}, b"<svg/>"),
        ):
            with patch.object(telegram, "request", side_effect=[chat, photo, file]) as bot, \
                    patch.object(telegram, "_connection") as download:
                response = download.return_value.getresponse.return_value
                response.status, response.read.return_value = 200, raw
                self.assertEqual(telegram.profile(self.token, self.chat, None),
                                 dict(id=self.chat, name="林", username="",
                                      avatar="" if photo == {"photos": []} else None))
                self.assertEqual(bot.call_args_list[1].args[1:3],
                                 ("getUserProfilePhotos", {"user_id": int(self.chat), "limit": 1}))
                if file:
                    self.assertEqual(bot.call_args.args[1:3], ("getFile", {"file_id": "small"}))
                if raw is None:
                    download.assert_not_called()
                else:
                    response.read.assert_called_once_with(telegram._AVATAR_LIMIT + 1)

    def test_external_bot_and_recipients_are_cached_across_restart_reorder_and_token_change(self):
        path = self.root / "external"
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        second = "76545678"

        def write(token, first, last):
            path.write_text(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_CHAT_IDS={first},{last}\n")

        write(self.token, self.chat, second)
        key = {"proof": self.svc.info()["testProof"]}
        for bad in ({"index": 0}, {"refresh": 1}, {"token": self.token}):
            with self.assertRaises(ValueError):
                self.api.action("bot", {**key, **bad})
        self.assertFalse(self.called)
        me = dict(id=123456, is_bot=True, first_name="提醒 🌐", username="demo_preview_bot")
        photos = {"photos": [[{"width": 160, "file_id": "photo"}]]}
        with patch.object(telegram, "request", side_effect=[me, photos, {"file_path": "photos/a.jpg"}]) as bot, \
                patch.object(telegram, "_connection") as download:
            response = download.return_value.getresponse.return_value
            response.status, response.read.return_value = 200, b"\xff\xd8\xff"
            profile = self.api.action("bot", key)["bot"]
            self.assertEqual(profile, dict(name="提醒 🌐", username="demo_preview_bot", avatar="data:image/jpeg;base64,/9j/"))
            self.assertEqual([c.args[1] for c in bot.call_args_list], ["getMe", "getUserProfilePhotos", "getFile"])
            self.assertEqual(bot.call_args_list[1].args[2], {"user_id": me["id"], "limit": 1})
        with patch.object(telegram, "profile", side_effect=[
            dict(name=n, username="", avatar="") for n in ("一", "二")
        ]):
            for i in range(2):
                self.api.action("profile", dict(key, index=i))
        write(self.token, second, self.chat)
        svc = reminders.Reminders(self.cfg, self.store)
        svc.initialize()
        api = Settings(svc)
        key = {"proof": svc.info()["testProof"]}
        snap = api.action("contacts", key)
        self.assertEqual([p["name"] for p in snap["people"]], ["二", "一"])
        self.assertEqual(snap["bot"], profile)
        self.assertNotIn("refresh", str(snap))
        self.assertEqual(api.action("bot", key)["bot"], profile)
        self.assertEqual(api.action("profile", dict(key, index=1))["person"]["name"], "一")
        self.assertFalse(self.called)
        for secret in (self.token, self.chat, second):
            self.assertNotIn(secret.encode(), svc.path.read_bytes())
        write(self.token + "_new", second, self.chat)
        with self.assertRaises(reminders.Conflict):
            api.action("bot", key)
        new = api.action("contacts", {"proof": svc.info()["testProof"]})
        self.assertTrue(all(p["refresh"] for p in [new["bot"], *new["people"]]))
        self.assertNotIn("demo_preview_bot", str(new))
        with closing(svc.connect()) as db:
            self.assertFalse(db.execute("SELECT 1 FROM telegram_profile_cache").fetchall())

    def test_cache_rejects_an_unrelated_bot_and_keeps_only_remaining_recipient(self):
        self.connect()
        self.clock += 61
        self.begin(add=True)
        self.step("recipient", chat="13572468")
        self.verify()
        key = {"proof": self.save()["testProof"]}
        with patch.object(telegram, "request", return_value=dict(id=999, is_bot=True, first_name="错误")) as bot:
            result = self.api.action("bot", key)
            self.assertTrue(result["incomplete"])
            self.assertNotIn("错误", str(result))
            bot.assert_called_once()
        with patch.object(telegram, "profile", side_effect=[
            dict(name=n, username="", avatar="") for n in ("移除", "保留")
        ]):
            for i in range(2):
                self.api.action("profile", dict(key, index=i))
        self.action("remove", confirm=True, index=0)
        with closing(self.svc.connect()) as db:
            names = [r[0] for r in db.execute("SELECT name FROM telegram_profile_cache")]
            self.assertNotIn("移除", names)
            self.assertIn("保留", names)
        snapshot = self.api.action("contacts", {"proof": self.svc.info()["testProof"]})
        self.assertEqual(snapshot["people"][0]["name"], "保留")
        self.assertNotIn("refresh", snapshot["people"][0])

    def test_manual_refresh_expiry_offline_backoff_and_explicit_photo_removal(self):
        key = {"proof": self.connect()["testProof"]}
        manual = {**key, "refresh": True}
        first = dict(name="原昵称", username="demo_preview_bot", avatar="data:image/jpeg;base64,/9j/")
        with patch.object(tg_profiles.time, "time", return_value=1000000) as now, \
                patch.object(telegram, "profile", side_effect=[
                    first, telegram.BotError(429, wait=600), dict(first, name="新昵称", avatar=None),
                    dict(first, name="新昵称", avatar=""), telegram.BotError(),
                ]) as fetch:
            self.assertEqual(self.api.action("bot", key)["bot"], first)
            now.return_value += tg_profiles.FRESH - 1
            self.assertEqual(self.api.action("contacts", key)["bot"], first)
            now.return_value += 1
            self.assertEqual(self.api.action("contacts", key)["bot"], dict(first, refresh=True))
            self.assertTrue(self.api.action("bot", key)["incomplete"])
            now.return_value += 599
            self.assertEqual(self.api.action("bot", manual)["bot"], first)
            self.assertEqual(fetch.call_count, 2)
            now.return_value += 1
            self.assertTrue(self.api.action("contacts", key)["bot"]["refresh"])
            self.assertEqual(self.api.action("bot", key)["bot"], dict(first, name="新昵称"))
            self.assertEqual(self.api.action("bot", manual)["bot"]["avatar"], "")
            self.assertTrue(self.api.action("bot", manual)["incomplete"])
            self.assertEqual(self.api.action("contacts", key)["bot"], dict(first, name="新昵称", avatar=""))
            self.api.action("bot", key)
            self.assertEqual(fetch.call_count, 5)
            now.return_value += tg_profiles.RETRY
            self.assertTrue(self.api.action("contacts", key)["bot"]["refresh"])

    def test_parallel_opens_share_one_lookup_and_disconnect_blocks_late_cache_write(self):
        key = {"proof": self.connect()["testProof"]}
        entered, release = threading.Event(), threading.Event()

        def lookup(*_):
            entered.set()
            self.assertTrue(release.wait(4))
            return dict(name="机器人", username="demo_preview_bot", avatar="")

        with patch.object(telegram, "profile", side_effect=lookup) as fetch, ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.api.action, "bot", key)
            self.assertTrue(entered.wait(2))
            second = pool.submit(self.api.action, "bot", key)
            self.assertTrue(self.api.action("contacts", key)["bot"]["refresh"])
            release.set()
            self.assertEqual(first.result()["bot"], second.result()["bot"])
            fetch.assert_called_once()
            entered.clear()
            release.clear()
            late = pool.submit(self.api.action, "profile", dict(key, index=0))
            self.assertTrue(entered.wait(2))
            self.action("disconnect", confirm=True)
            release.set()
            with self.assertRaises(reminders.Conflict):
                late.result()
        with closing(self.svc.connect()) as db:
            self.assertFalse(db.execute("SELECT 1 FROM telegram_profile_cache").fetchall())

    def test_reject_external_replacement_between_confirmation_and_test(self):
        path = self.root / "legacy"
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        path.write_text(f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_ID={self.chat}\n")
        proof = self.svc.info()["testProof"]
        path.write_text(f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_ID=13572468\n")
        with self.assertRaises(reminders.Conflict):
            self.action("test", confirm=True, failedOnly=False, proof=proof)
        self.assertFalse(self.called)

    def test_external_config_is_read_only_and_does_not_revive_after_disconnect(self):
        path = self.root / "legacy"
        content = f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_ID={self.chat}\n"
        path.write_text(content)
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        self.assertTrue(self.svc.info()["ready"])
        self.assertEqual(self.begin(True)["stage"], "manual")
        self.step("recipient", chat=self.chat)
        self.verify()
        self.assertEqual(self.save()["channel"]["source"], "managed")
        self.action("disconnect", confirm=True)
        self.svc.initialize()
        self.assertFalse(self.svc.channel()[1])
        self.assertEqual(path.read_text(), content)

    def test_refresh_delivery_retries_persist_without_replaying_other_recipients(self):
        path = self.root / "legacy"
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        path.write_text(f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_IDS={self.chat},13572468\n")
        initial = util.now()
        since = int(initial.timestamp())
        self.store.update(lambda s: s["sources"].update(source={
            "ok": False, "consecutive_failures": 1, "needs_review": True,
            "notify_since": since, "notify_at": since,
        }))
        manager = RefreshManager(self.cfg, self.store)
        with patch.object(telegram, "send_private", side_effect=[
                ("sent", 0), ("retry", 60), ("sent", 0), ("retry", 60), ("unknown", 0), ("sent", 0),
                ("sent", 0), ("sent", 0)]) as send, patch.object(util, "now", return_value=initial) as clock:
            manager.retry_notifications()
            manager.retry_notifications()
            self.assertEqual(send.call_count, 2)
            self.assertEqual(self.store.state["sources"]["source"]["notify_at"], since + 60)
            restarted = StateStore(self.cfg)
            manager = RefreshManager(self.cfg, restarted)
            clock.return_value = initial + dt.timedelta(seconds=61)
            manager.retry_notifications()
            self.assertEqual(send.call_count, 3)
            self.assertNotIn("notify_at", restarted.state["sources"]["source"])
            restarted.update(lambda s: s["sources"]["source"].update(ok=True, notify_at=since + 61))
            manager.retry_notifications()
            self.assertEqual(send.call_count, 5)
            clock.return_value = initial + dt.timedelta(seconds=125)
            manager.retry_notifications()
            manager.retry_notifications()
            self.assertEqual(send.call_count, 6)
            self.assertFalse(restarted.state["alerts"]["source"]["alerted"])
            restarted.update(lambda s: s["sources"]["source"].update(ok=False, notify_at=since + 125))
            manager.retry_notifications()
            self.assertEqual(send.call_count, 8)

    def test_old_success_is_read_only_until_new_incident(self):
        path = self.root / "legacy"
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        path.write_text(f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_IDS={self.chat}\n")
        manager = RefreshManager(self.cfg, self.store)
        self.store.update(lambda s: s["sources"].update(source={"ok": False, "consecutive_failures": 2}))
        manager._source_alert(self.store.state, self.source, False)
        self.store.update(lambda s: s["sources"]["source"].update(ok=True))
        manager.retry_notifications()
        self.assertEqual(len(self.sent), 1)
        with patch.object(util, "now", return_value=util.now() + dt.timedelta(hours=1)):
            since = int(util.now().timestamp())
            self.store.update(lambda s: s["sources"]["source"].update(ok=False, notify_at=since, notify_since=since))
            manager.retry_notifications()
        self.assertEqual(len(self.sent), 2)
        self.assertNotIn("恢复", self.sent[-1]["text"])

    def test_incidents_and_recoveries_are_private_and_per_recipient(self):
        path = self.root / "legacy"
        self.cfg["tg"] = dict(enabled=True, env_file=str(path))
        path.write_text(f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_IDS={self.chat}\n")
        state = self.store.state
        state["sources"]["source"] = {"consecutive_failures": 2}
        ref = RefreshManager(self.cfg, self.store)
        ref._source_alert(state, self.source, False)
        ref._source_alert(state, self.source, False)
        self.assertEqual(len(self.sent), 1)
        path.write_text(f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_IDS={self.chat},13572468\n")
        ref._source_alert(state, self.source, True)
        self.assertEqual([r["chat_id"] for r in self.sent], [self.chat, self.chat])
        monitor._maybe_alert(self.cfg, self.store, dict(ok=False, ip="sensitive", node="sensitive"))
        self.assertEqual(len(self.sent), 4)
        monitor._maybe_alert(self.cfg, self.store, dict(ok=False), self.store.state["check"])
        self.assertEqual(len(self.sent), 4)
        with patch.object(util, "now", return_value=util.now() + dt.timedelta(hours=25)):
            monitor._maybe_alert(self.cfg, self.store, dict(ok=False), self.store.state["check"])
        self.assertEqual(len(self.sent), 6)
        self.assertNotIn("sensitive", json.dumps(self.sent))
