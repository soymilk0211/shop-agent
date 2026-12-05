"""Channel abstraction. Each channel parses inbound payloads and sends outbound text.
To add WhatsApp: subclass Channel (see WhatsAppChannel stub), add a webhook route in main.py."""
import base64
import hashlib
import hmac
import json

import httpx

from .config import env


def verify_line_signature(secret: str, body: bytes, signature: str) -> bool:
    if not secret or not signature:
        return False
    digest = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(digest.encode(), signature.encode())  # bytes: str with non-ASCII would raise TypeError -> 500


def verify_telegram_secret(expected: str, header: str) -> bool:
    return bool(expected) and hmac.compare_digest(expected.encode(), (header or "").encode())


class Channel:
    name = ""

    def enabled(self) -> bool:
        raise NotImplementedError

    def send(self, external_id: str, text: str, chips: list[str] | None = None, **ctx) -> None:
        raise NotImplementedError


class TelegramChannel(Channel):
    name = "telegram"

    def enabled(self):
        return bool(env("TELEGRAM_BOT_TOKEN"))

    def send(self, external_id, text, chips=None, **ctx):
        body = {"chat_id": external_id, "text": text}
        if chips:
            body["reply_markup"] = {"keyboard": [[{"text": c}] for c in chips], "one_time_keyboard": True, "resize_keyboard": True}
        else:
            body["reply_markup"] = {"remove_keyboard": True}
        httpx.post(f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/sendMessage", json=body, timeout=15).raise_for_status()


class LineChannel(Channel):
    name = "line"

    def enabled(self):
        return bool(env("LINE_CHANNEL_SECRET") and env("LINE_CHANNEL_ACCESS_TOKEN"))

    def send(self, external_id, text, chips=None, reply_token=None, **ctx):
        msg = {"type": "text", "text": text[:5000]}
        if chips:
            msg["quickReply"] = {"items": [{"type": "action", "action": {"type": "message", "label": c[:20], "text": c}} for c in chips[:13]]}
        headers = {"Authorization": f"Bearer {env('LINE_CHANNEL_ACCESS_TOKEN')}"}
        if reply_token:  # reply tokens are free and single-use; admin replies later must use push
            url, body = "https://api.line.me/v2/bot/message/reply", {"replyToken": reply_token, "messages": [msg]}
        else:
            url, body = "https://api.line.me/v2/bot/message/push", {"to": external_id, "messages": [msg]}
        httpx.post(url, json=body, headers=headers, timeout=15).raise_for_status()


class WhatsAppChannel(Channel):
    """Stub: implement send() with the WhatsApp Cloud API and add /webhook/whatsapp. See README roadmap."""
    name = "whatsapp"

    def enabled(self):
        return False


CHANNELS = {c.name: c for c in (TelegramChannel(), LineChannel(), WhatsAppChannel())}


def parse_telegram(update: dict):
    m = update.get("message") or {}
    if m.get("text") and m.get("chat", {}).get("id") is not None:
        return str(m["chat"]["id"]), m["text"]
    return None


def parse_line(payload: dict):
    for ev in payload.get("events", []):
        m = ev.get("message") or {}
        if ev.get("type") == "message" and m.get("type") == "text" and ev.get("source", {}).get("userId"):
            yield ev["source"]["userId"], m["text"], ev.get("replyToken")


def safe_send(channel: str, external_id: str, text: str, chips=None, **ctx) -> bool:
    """Best-effort outbound; channel outages must not break the webhook response."""
    ch = CHANNELS.get(channel)
    if not ch or not ch.enabled():
        return False
    try:
        ch.send(external_id, text, chips, **ctx)
        return True
    except httpx.HTTPError:
        return False
