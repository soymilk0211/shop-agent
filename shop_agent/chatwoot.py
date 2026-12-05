"""Optional Chatwoot (self-hosted, open-source Intercom) integration via the public Client API of an API-channel inbox.
No agent token needed. Enabled only when CHATWOOT_BASE_URL and CHATWOOT_INBOX_IDENTIFIER are set."""
import hmac

import httpx

from .config import env

ROLE = {"user": "", "bot": "【機器人】", "human": "【店家】"}


def enabled() -> bool:
    return bool(env("CHATWOOT_BASE_URL") and env("CHATWOOT_INBOX_IDENTIFIER"))


def token_ok(token: str) -> bool:
    exp = env("CHATWOOT_WEBHOOK_TOKEN")
    return bool(exp) and hmac.compare_digest(exp.encode(), (token or "").encode())


def _url(*parts) -> str:
    return "/".join([env("CHATWOOT_BASE_URL").rstrip("/"), "public/api/v1/inboxes", env("CHATWOOT_INBOX_IDENTIFIER"), *map(str, parts)])


def _post(url: str, body: dict) -> dict:
    r = httpx.post(url, json=body, timeout=15)
    r.raise_for_status()
    return r.json()


def ensure(db, conv: dict) -> dict:
    """Create (once) the Chatwoot contact + conversation for this conversation and store the mapping."""
    m = db.one("SELECT * FROM chatwoot_map WHERE conv_id=?", (conv["id"],))
    if m:
        return m
    contact = _post(_url("contacts"), {"identifier": f"{conv['channel']}:{conv['external_id']}", "name": f"{conv['channel']} #{conv['id']}"})
    source_id = contact.get("source_id") or contact.get("identifier")
    cw = _post(_url("contacts", source_id, "conversations"), {})
    db.x("INSERT INTO chatwoot_map(conv_id,contact,cw_conv) VALUES(?,?,?)", (conv["id"], source_id, cw["id"]))
    return db.one("SELECT * FROM chatwoot_map WHERE conv_id=?", (conv["id"],))


def sync(db, conv_id: int, handoff: bool = False) -> None:
    """Mirror the conversation: on handoff / human takeover, or always when 'mirror all' is on.
    Pushes every message not yet sent (the first sync therefore carries the whole transcript)."""
    if not enabled():
        return
    conv = db.one("SELECT * FROM conversations WHERE id=?", (conv_id,))
    if not (handoff or conv["needs_human"] or conv["human_taken_over"] or db.get("chatwoot_mirror_all") == "1"):
        return
    m = ensure(db, conv)
    for msg in db.q("SELECT id,role,text FROM messages WHERE conv_id=? AND id>? AND role!='human' ORDER BY id", (conv_id, m["synced"])):
        _post(_url("contacts", m["contact"], "conversations", m["cw_conv"], "messages"), {"content": ROLE[msg["role"]] + msg["text"]})
        db.x("UPDATE chatwoot_map SET synced=? WHERE conv_id=?", (msg["id"], conv_id))


def incoming(db, payload: dict) -> int | None:
    """Parse a Chatwoot webhook payload. Returns the conversation id and text to relay, or None to ignore."""
    if payload.get("event") != "message_created" or payload.get("private"):
        return None
    if payload.get("message_type") not in ("outgoing", 1) or not (payload.get("content") or "").strip():
        return None
    m = db.one("SELECT conv_id FROM chatwoot_map WHERE cw_conv=?", ((payload.get("conversation") or {}).get("id"),))
    return m["conv_id"] if m else None
