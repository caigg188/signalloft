"""Telegram Bot API transport. Never include Telegram paths or response text in errors."""

from __future__ import annotations

import base64
import http.client
import json
import re
import unicodedata
import urllib.parse
from contextlib import closing

from .util import load_env_file, parse_chat_ids

TOKEN = re.compile(r"[1-9][0-9]{0,18}:[A-Za-z0-9_-]{1,160}")
PRIVATE = re.compile(r"[1-9][0-9]{0,15}")


def valid_chat(value):
    return isinstance(value, str) and bool(PRIVATE.fullmatch(value)) and int(value) < 2**52


def external(config):
    """Only explicitly configured legacy files are read. Never infer a personal path."""
    tg = config.get("tg", {})
    if not tg.get("enabled", True) or not tg.get("env_file"):
        return "", [], False
    try:
        env = load_env_file(tg["env_file"])
    except (UnicodeError, ValueError, TypeError):
        return "", [], False
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    raw = env.get("TELEGRAM_CHAT_IDS") or env.get("TELEGRAM_CHAT_ID", "")
    chats = parse_chat_ids(raw)
    if not TOKEN.fullmatch(token) or not chats:
        return "", [], False
    private = (
        len(chats) in (1, 2)
        and len(chats) == len(re.findall(r"[^,;\s]+", raw))
        and all(map(valid_chat, chats))
    )
    return token, chats, private


class BotError(Exception):
    def __init__(self, code=0, wait=0, uncertain=False):
        self.code, self.wait, self.uncertain = code, wait, uncertain
        super().__init__(
            {
                400: "无法识别此私聊，请先向机器人发送 /start，并检查个人数字 ID",
                401: "Token 无效或已撤销，请从 @BotFather 重新复制",
                404: "无法验证机器人，请检查 Token 是否完整",
                403: "机器人无法向此账号发消息，请解除屏蔽并发送 /start",
                409: "其他服务正在使用此机器人，请改用手动私聊 ID",
                429: f"Telegram 请求受限，请在 {wait} 秒后重试",
            }.get(code, "无法连接 Telegram，请检查网络和本机代理后重试")
        )


def _connection(proxy):
    host = "api.telegram.org"
    if not proxy:
        return http.client.HTTPSConnection(host, timeout=8)
    url = urllib.parse.urlsplit(proxy)
    if url.scheme != "http" or not url.hostname:
        raise BotError()
    conn = http.client.HTTPSConnection(url.hostname, url.port or 80, timeout=8)
    conn.set_tunnel(host, 443)
    return conn


def request(token, method, payload, proxy):
    """One TLS request. A lost response to sendMessage is not permission to repeat it."""
    conn = None
    posted = False
    try:
        conn = _connection(proxy)
        body = json.dumps(payload)
        conn.connect()
        posted = True
        conn.request("POST", f"/bot{token}/{method}", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        data = json.loads(response.read(2**20 if method == "getUpdates" else 65536))
        if isinstance(data, dict):
            if response.status == 200 and data.get("ok") is True:
                return data.get("result")
            if data.get("ok") is False:
                code = data.get("error_code", response.status)
                wait = (data.get("parameters") or {}).get("retry_after")
                if type(code) is int:
                    raise BotError(code, wait if type(wait) is int and 0 < wait <= 2**31 else 60)
    except (OSError, http.client.HTTPException, ValueError, AttributeError, RecursionError):
        pass
    finally:
        if conn is not None:
            conn.close()
    raise BotError(uncertain=posted)


def send_private(token: str, chat: str, text: str, proxy: str | None) -> tuple[str, int]:
    try:
        request(
            token,
            "sendMessage",
            {"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True},
            proxy,
        )
        return "sent", 0
    except BotError as exc:
        if exc.uncertain:
            return "unknown", 0
        if exc.code == 429:
            return "retry", exc.wait
        return ("retry" if not exc.code or exc.code >= 500 else "failed"), 0


_AVATAR_LIMIT = 512 * 1024


def _avatar(token, chat, proxy):
    """An empty string means removal. None means the previous image may still be valid."""
    photo = chat.get("photo")
    fid = photo.get("small_file_id") if isinstance(photo, dict) else None
    if not fid:
        result = request(token, "getUserProfilePhotos", {"user_id": chat["id"], "limit": 1}, proxy)
        photos = result.get("photos") if isinstance(result, dict) else None
        if photos == []:
            return ""
        if not photos:
            return None
        sizes = [p for p in photos[0] if isinstance(p, dict) and type(p.get("width")) is int]
        if not sizes:
            return None
        fid = min(sizes, key=lambda p: abs(p["width"] - 160)).get("file_id")
    if not isinstance(fid, str) or not fid:
        return None

    # Telegram download URLs contain the Bot token. Only return bounded raster image bytes.
    file = request(token, "getFile", {"file_id": fid}, proxy)
    if not isinstance(file, dict) or file.get("file_size", 0) > _AVATAR_LIMIT:
        return None
    path = file.get("file_path", "")
    if not re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.(?:jpe?g|png|webp)", path):
        return None
    with closing(_connection(proxy)) as conn:
        conn.request("GET", f"/file/bot{token}/{path}")
        response = conn.getresponse()
        if response.status != 200:
            return None
        data = response.read(_AVATAR_LIMIT + 1)
    if len(data) > _AVATAR_LIMIT:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        mime = "jpeg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "png"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "webp"
    else:
        return None
    return f"data:image/{mime};base64," + base64.b64encode(data).decode("ascii")


def _display_text(value):
    if not isinstance(value, str):
        return ""
    # Keep emoji and joiners, but not control characters or direction overrides.
    return "".join(c for c in value if unicodedata.category(c) not in ("Cc", "Cs")
                   and c not in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069").strip()[:128]


def profile(token, cid, proxy):
    """Read the bot itself (cid=None) or one bound private chat without consuming updates."""
    if cid is None:
        chat = request(token, "getMe", {}, proxy)
        if (not isinstance(chat, dict) or chat.get("is_bot") is not True
                or type(chat.get("id")) is not int or str(chat["id"]) != token.partition(":")[0]):
            raise BotError()
    else:
        chat = request(token, "getChat", {"chat_id": cid}, proxy)
        if (not isinstance(chat, dict) or chat.get("type") != "private" or chat.get("is_bot")
                or type(chat.get("id")) is not int or str(chat["id"]) != cid):
            raise BotError(400)
    name = " ".join(filter(None, (_display_text(chat.get(k)) for k in ("first_name", "last_name"))))
    username = _display_text(chat.get("username"))
    result = {"id": cid, "name": name, "username": username, "avatar": None}
    try:
        result["avatar"] = _avatar(token, chat, proxy)
    except BotError as exc:
        if exc.code == 429:
            result["retry_after"] = exc.wait
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, IndexError):
        pass
    return result
