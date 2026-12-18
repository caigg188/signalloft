"""Short-lived Telegram pairing. Only a confirmed private recipient can enter a draft."""

from __future__ import annotations

import hmac
import math
import re
import secrets
import threading
import time
from dataclasses import dataclass, field, replace

import segno

from . import telegram, tg_channel
from .tg_channel import Channel, person_view


class PairError(Exception):
    """Only static, credential-free user feedback may leave this boundary."""


@dataclass(repr=False)
class Draft:
    channel: Channel
    revision: int
    expires: float
    session: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    nonce: str = ""
    until: float = 0
    candidate: tuple = ()
    challenge: bytes = b""
    attempts: int = 0
    verified: bool = False
    stage: str = "manual"

    def view(self):
        result = dict(
            session=self.session,
            stage=self.stage,
            username=self.channel.username,
            dedicated=self.channel.dedicated,
            seconds=max(0, math.ceil(self.until - time.monotonic())),
        )
        if self.candidate:
            result["person"] = person_view(*self.candidate)
        if self.stage == "pair":
            result["url"] = f"https://t.me/{self.channel.username}?start={self.nonce}"
            qr = segno.make(result["url"], micro=False, error="M")
            result["qr"] = ["".join(str(int(cell)) for cell in row) for row in qr.matrix]
        if self.verified:
            result["people"] = self.channel.public()["people"]
        return result


def candidate(data):
    if (
        not isinstance(data, dict)
        or data.get("type") != "private"
        or not telegram.valid_chat(str(data.get("id")))
    ):
        raise PairError("请先在 Telegram 私聊此机器人并发送 /start，群组和频道暂不支持")
    return str(data["id"]), tg_channel.label(data.get("first_name") or data.get("username", ""))


class Pairing:
    def __init__(self, config):
        self.proxy = config.get("fetch_proxy")
        self.lock = threading.RLock()
        self.draft = None
        self.cooldowns = {}
        self.key = secrets.token_bytes(32)
        self.timer = None

    def cancel(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        self.draft = None

    def expire(self, session):
        with self.lock:
            if self.draft and session == self.draft.session:
                self.cancel()

    def check(self, session, revision):
        d = self.draft
        if not d or d.session != session or d.expires <= time.monotonic() or d.revision != revision:
            raise PairError("配置已更新或验证已超时，请关闭并重新打开设置")
        return d

    def begin(self, body, current, version):
        add = body == {"revision": version, "add": True} and body.get("add") is True
        if add:
            if current.source != "managed" or current.broken or len(current.people) != 1:
                raise PairError("当前无法追加收件人")
            token, dedicated = current.token, current.dedicated
        else:
            if set(body) != {"revision", "token", "dedicated"} or type(body["dedicated"]) is not bool:
                raise ValueError
            if not isinstance(body["token"], str):
                raise ValueError
            token, dedicated = body["token"].strip(), body["dedicated"]
            if not telegram.TOKEN.fullmatch(token):
                raise PairError("Token 格式无效，请复制 @BotFather 给出的完整 API Token")
        me = telegram.request(token, "getMe", {}, self.proxy)
        if (
            not isinstance(me, dict)
            or me.get("is_bot") is not True
            or str(me.get("id")) != token.partition(":")[0]
            or not re.fullmatch(r"[A-Za-z0-9_]{5,32}", me.get("username", ""))
        ):
            raise PairError("无法确认机器人身份，请重新验证 Token")
        # Never poll an external file's shared bot even when the user picked dedicated.
        if current.source == "external" and current.token.partition(":")[0] == str(me["id"]):
            dedicated = False
        same_bot = current.source == "managed" and current.token.partition(":")[0] == str(me["id"])
        channel = Channel("new", token, me["username"], current.people if add else (), dedicated)
        d = Draft(channel, version, time.monotonic() + 600)
        if same_bot and not add:
            # Changing the token for the same bot never broadens its allowlist.
            d.channel = replace(
                channel, people=current.people[:-1], dedicated=current.dedicated and dedicated
            )
            d.candidate = current.people[-1]
            d.stage = "candidate"
        elif dedicated:
            self.link(d)
        self.cancel()
        self.draft = d
        self.timer = threading.Timer(600, self.expire, args=(d.session,))
        self.timer.daemon = True
        self.timer.start()
        if d.candidate:
            return self.candidate_view(d)
        return d.view()

    def link(self, d):
        if not d.channel.dedicated:
            raise PairError("复用的机器人仅支持手动验证")
        info = telegram.request(d.channel.token, "getWebhookInfo", {}, self.proxy)
        if not isinstance(info, dict) or info.get("url") != "":
            d.stage = "webhook"
            d.channel = replace(d.channel, dedicated=False)
            return
        d.nonce = secrets.token_urlsafe(24)
        d.until = min(d.expires, time.monotonic() + 300)
        d.stage = "pair"

    def choose(self, d, chat):
        person = candidate(chat)
        if person[0] in dict(d.channel.people) or person[0] == d.channel.token.partition(":")[0]:
            raise PairError("该账号已经添加或不是个人账号，请更换收件人")
        d.candidate, d.nonce, d.stage = person, "", "candidate"
        return self.candidate_view(d)

    def candidate_view(self, d):
        return {**d.view(), "cooldown": max(0, math.ceil(self.next_send(d) - time.monotonic()))}

    def poll(self, d):
        if d.stage != "pair":
            return d.view()
        if time.monotonic() >= d.until:
            d.stage = "expired"
            return d.view()
        try:
            # No offset, deleteWebhook or allowed_updates. Do not acknowledge unrelated updates.
            rows = telegram.request(d.channel.token, "getUpdates", {"timeout": 3, "limit": 100}, self.proxy)
        except telegram.BotError as exc:
            if exc.code != 409:
                raise
            rows = None
        if time.monotonic() >= d.until:
            d.stage = "expired"
            return d.view()
        if isinstance(rows, list):
            for row in rows:
                msg = row.get("message") if isinstance(row, dict) else None
                if not isinstance(msg, dict) or msg.get("text") != "/start " + d.nonce:
                    continue
                sender, chat = msg.get("from") or {}, msg.get("chat") or {}
                if (
                    sender.get("is_bot") is not False
                    or chat.get("type") != "private"
                    or sender.get("id") != chat.get("id")
                    or "forward_origin" in msg
                    or "forward_date" in msg
                    or "sender_chat" in msg
                    or "via_bot" in msg
                ):
                    continue
                return self.choose(d, chat)
            if len(rows) < 100:
                return {"stage": "waiting", "delay": 3 if rows else 1}
        d.stage = "conflict"
        d.channel = replace(d.channel, dedicated=False)
        return d.view()

    def limits(self, d):
        return ("all", "bot:" + d.channel.username, "target:" + d.candidate[0])

    def next_send(self, d):
        return max(self.cooldowns.get(k, 0) for k in self.limits(d))

    def challenge(self, d):
        if d.stage not in ("candidate", "code", "unknown", "blocked") or not d.candidate:
            raise PairError("请先核对收件人")
        now = time.monotonic()
        self.cooldowns = {k: v for k, v in self.cooldowns.items() if v > now}
        chat = d.candidate[0]
        keys = self.limits(d)
        wait = self.next_send(d) - now
        if wait > 0:
            raise PairError(f"请在 {math.ceil(wait)} 秒后重发验证码")
        for k in keys:
            self.cooldowns[k] = now + 60
        pin = f"{secrets.randbelow(1000000):06}"
        d.challenge = hmac.digest(self.key, (d.session + chat + pin).encode(), "sha256")
        d.attempts = 0
        d.until = min(d.expires, now + 300)
        text = (
            f"SignalLoft · 收件人验证\n你的验证码是 {pin}，5 分钟内有效。\n"
            "仅在本机 SignalLoft 面板输入，请勿转发。若非本人操作，请忽略。"
        )
        result, delay = telegram.send_private(d.channel.token, chat, text, self.proxy)
        d.stage = {"sent": "code", "unknown": "unknown"}.get(result, "blocked")
        if d.stage == "blocked":
            d.challenge = b""
        if delay:
            self.cooldowns[keys[1]] = now + max(60, delay)
        return {**d.view(), "cooldown": max(60, delay)}

    def verify(self, d, pin):
        if d.stage not in ("code", "unknown") or not d.challenge or time.monotonic() >= d.until:
            raise PairError("验证码已失效，请重新发送")
        if not isinstance(pin, str) or not re.fullmatch(r"[0-9]{6}", pin):
            raise PairError("请输入 6 位数字")
        expected = hmac.digest(self.key, (d.session + d.candidate[0] + pin).encode(), "sha256")
        if not hmac.compare_digest(d.challenge, expected):
            d.attempts += 1
            if d.attempts >= 5:
                d.challenge = b""
                raise PairError("错误次数过多，请重新发送验证码")
            raise PairError(f"验证码不正确，还可尝试 {5 - d.attempts} 次")
        d.challenge = b""
        d.channel = replace(d.channel, people=d.channel.people + (d.candidate,))
        d.stage, d.verified = "verified", True
        return d.view()

    def step(self, action, body, version):
        body = body.copy()
        d = self.check(body.pop("session"), version)
        if action == "cancel" and not body:
            self.cancel()
            return {}
        if d.verified:
            raise PairError("此收件人已经验证，请保存或取消")
        if action == "poll" and not body:
            return self.poll(d)
        if action in ("link", "manual") and not body:
            d.candidate, d.challenge, d.nonce, d.stage = (), b"", "", "manual"
            if action == "link":
                self.link(d)
            return d.view()
        if action == "recipient" and set(body) == {"chat"} and d.stage in ("manual", "webhook", "conflict"):
            cid = body["chat"]
            if not telegram.valid_chat(cid):
                raise PairError("请填写个人数字 ID，暂不支持群聊、频道或用户名")
            chat = telegram.request(d.channel.token, "getChat", {"chat_id": cid}, self.proxy)
            if not isinstance(chat, dict) or str(chat.get("id")) != cid or chat.get("is_bot"):
                raise PairError("私聊身份无法确认")
            return self.choose(d, chat)
        if action == "challenge" and body == {"confirm": True} and body["confirm"] is True:
            return self.challenge(d)
        if action == "verify" and set(body) == {"pin"}:
            return self.verify(d, body["pin"])
        raise ValueError
