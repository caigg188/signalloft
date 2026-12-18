"""One transactional entry point for recipient, rule and channel changes."""

from __future__ import annotations

import hmac
import json
import secrets
from contextlib import closing
from dataclasses import replace

from . import tg_channel
from .reminders import Conflict, validate
from .tg_pairing import Pairing
from .tg_profiles import Profiles


class Settings:
    def __init__(self, reminders):
        self.svc = reminders
        self.config = reminders.config
        self.pairing = Pairing(self.config)
        self.profiles = Profiles(reminders)
        self.key = secrets.token_bytes(32)
        self.failed = None

    def action(self, action, body):
        # Optional profile lookups must never hold the pairing or notification lock.
        if action == "contacts":
            return self.profiles.contacts(body)
        if action in ("profile", "bot"):
            return self.profiles.fetch(action, body)
        # Never overlap a new candidate or code with another operation on this draft.
        with self.pairing.lock:
            with closing(self.svc.connect()) as db:
                db.execute("BEGIN")
                version, prefs = self.svc.settings(db)
                current = tg_channel.read(self.config, db)
                db.commit()
                if action in ("poll", "cancel", "manual", "link", "recipient", "challenge", "verify"):
                    return self.pairing.step(action, body, version)
                if type(body.get("revision")) is not int or version != body["revision"]:
                    raise Conflict("配置已在其他窗口更新，请关闭并重新打开")
                if action == "begin":
                    return self.pairing.begin(body, current, version)
                with tg_channel.dispatch:
                    if action == "test":
                        if self.svc.settings(db)[0] != version or tg_channel.read(self.config, db) != current:
                            raise Conflict("配置已修改，请重新打开")
                        return self.test(body, current, version)
                    return self.update(db, action, body, current, version, prefs)

    def test(self, body, current, version):
        if (
            set(body) != {"revision", "confirm", "failedOnly", "proof"}
            or body["confirm"] is not True
            or type(body["failedOnly"]) is not bool
        ):
            raise ValueError
        if body["proof"] != self.svc.test_proof(current):
            raise Conflict("收件人已变化，请关闭并重新打开设置")
        previous = None
        if body["failedOnly"]:
            if not self.failed or self.failed[:2] != (version, current.targets(self.config)):
                raise Conflict("测试记录已变化，请重新确认")
            previous = self.failed[2]
        results = self.svc.test(previous=previous, channel=current)
        self.failed = (
            (version, current.targets(self.config), results)
            if any(s in ("retry", "failed") for s in results)
            else None
        )
        return {"results": results}

    def update(self, db, action, body, current, version, prefs):
        channel = current
        if action in ("preview", "save"):
            fields = {"revision", "session", "settings", "refresh", "google", "resume"}
            if action == "save":
                fields.add("proof")
            if set(body) != fields or any(type(body[k]) is not bool for k in ("refresh", "google", "resume")):
                raise ValueError
            if not isinstance(body["session"], str):
                raise ValueError
            prefs = validate(body["settings"])
            if not any([prefs["enabled"], body["refresh"], body["google"]]):
                raise Conflict("请选择至少一项通知，或使用暂停全部通知")
            if body["session"]:
                d = self.pairing.check(body["session"], version)
                if not d.verified:
                    raise Conflict("请先验证收件人")
                channel = d.channel
            if not channel.private or not channel.people:
                raise Conflict("请先连接 Telegram 并验证私聊账号")
            channel = replace(
                channel,
                refresh=body["refresh"],
                google=body["google"],
                paused=current.paused and not current.broken and not body["resume"],
            )
            plan = self.svc.preview(prefs, {} if channel.paused else channel.targets(self.config))
            # Bind a preview to its draft, targets, rules, and immediate impact.
            basis = json.dumps(
                [
                    version,
                    body["session"],
                    channel.token,
                    channel.people,
                    prefs,
                    channel.paused,
                    channel.refresh,
                    channel.google,
                    plan,
                ],
                sort_keys=True,
            )
            proof = hmac.digest(self.key, basis.encode(), "sha256").hex()
            if action == "preview":
                return {**plan, "proof": proof}
            if not hmac.compare_digest(proof, body["proof"]):
                raise Conflict("发送预估已变化，请重新检查并保存")
        elif action in ("pause", "disconnect", "remove"):
            expected = {"revision", "confirm"}
            if action == "remove":
                expected.add("index")
            if set(body) != expected or body["confirm"] is not True:
                raise ValueError
            if action == "pause":
                channel = replace(channel, paused=True)
            elif action == "disconnect":
                channel = tg_channel.Channel()
                prefs = {**prefs, "enabled": False}
            else:
                idx = body["index"]
                if (
                    channel.source != "managed"
                    or len(channel.people) != 2
                    or type(idx) is not int
                    or idx not in (0, 1)
                ):
                    raise ValueError
                channel = replace(channel, people=(channel.people[1 - idx],))
        else:
            raise ValueError

        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                if self.svc.settings(db)[0] != version or tg_channel.read(self.config, db) != current:
                    raise Conflict("配置已修改，请重新打开")
                tg_channel.save(self.config, db, current, channel)
                db.execute(
                    "UPDATE reminder_config SET revision=revision+1,settings=? WHERE id=1",
                    (json.dumps(prefs),),
                )
        finally:
            tg_channel.cleanup(self.config, db)
        self.failed = None
        self.pairing.cancel()
        return {"reminders": self.svc.info()}
