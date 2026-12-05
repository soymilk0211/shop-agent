import base64
import hashlib
import hmac
import json

import httpx

from shop_agent.channels import verify_line_signature


def sign(secret, body):
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


def test_telegram_disabled_without_token(client):
    assert client.post("/webhook/telegram", json={}).status_code == 404


def test_telegram_secret_check_and_reply(client, monkeypatch, db):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "topsecret")
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append((url, kw["json"])) or httpx.Response(200, request=httpx.Request("POST", url)))
    upd = {"message": {"chat": {"id": 42}, "text": "運費多少"}}
    assert client.post("/webhook/telegram", json=upd).status_code == 403
    assert client.post("/webhook/telegram", json=upd, headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"}).status_code == 403
    assert not sent
    assert client.post("/webhook/telegram", json=upd, headers={"X-Telegram-Bot-Api-Secret-Token": "topsecret"}).status_code == 200
    assert sent[0][0].endswith("/bot123:abc/sendMessage") and sent[0][1]["chat_id"] == "42" and "NT$" in sent[0][1]["text"]
    assert db.one("SELECT channel FROM conversations")["channel"] == "telegram"


def test_telegram_empty_configured_secret_rejects(client, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    assert client.post("/webhook/telegram", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": ""}).status_code == 403


def test_line_signature_verify():
    body = b'{"events":[]}'
    assert verify_line_signature("s", body, sign("s", body))
    assert not verify_line_signature("s", body, sign("other", body))
    assert not verify_line_signature("s", body, "") and not verify_line_signature("", body, "x")


def test_line_webhook(client, monkeypatch, db):
    monkeypatch.setenv("LINE_CHANNEL_SECRET", "linesecret")
    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "tok")
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append((url, kw)) or httpx.Response(200, request=httpx.Request("POST", url)))
    body = json.dumps({"events": [{"type": "message", "replyToken": "rt1", "source": {"userId": "U1"}, "message": {"type": "text", "text": "怎麼付款"}}]}).encode()
    h = {"X-Line-Signature": sign("linesecret", body), "Content-Type": "application/json"}
    assert client.post("/webhook/line", content=body, headers={**h, "X-Line-Signature": "bad"}).status_code == 403
    assert not sent
    assert client.post("/webhook/line", content=body, headers=h).status_code == 200
    url, kw = sent[0]
    assert url.endswith("/message/reply") and kw["json"]["replyToken"] == "rt1" and kw["headers"]["Authorization"] == "Bearer tok"


def test_line_disabled_without_env(client):
    assert client.post("/webhook/line", content=b"{}").status_code == 404
