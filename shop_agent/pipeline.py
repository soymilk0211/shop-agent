from .config import now_local_iso
"""Automation pipeline: classify -> append to a sheet -> notify the owner (+ sandboxed customer auto-reply).
Every sink/notifier is isolated: one failing never breaks the others, the chat, or the run record."""
import csv
import json
import re
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import httpx

from . import llm
from .config import env
from .intents import detect, mood as rule_mood

CATS = ["詢價", "批發", "訂單問題", "客訴", "其他"]
URGENCY = ["高", "中", "低"]
COLS = ["time", "source", "name", "contact", "product", "quantity", "intent", "category", "urgency", "summary", "message"]
URGENT = re.compile(r"急|馬上|立刻|今天|明天|盡快|urgent|asap", re.I)
INTENT_CAT = {"complaint": "客訴", "order_status": "訂單問題", "wholesale": "批發", "quote": "詢價", "restock": "詢價"}
REASON = {"human": "客人要求真人", "complaint": "客訴", "low_confidence": "機器人答不出來", "no_result": "查不到資料", "medical": "醫療相關提問（未回答）", "order_limit": "訂單查詢次數過多", "order_status": "訂單查詢"}
MOODS = ["生氣", "焦急", "一般"]


# ---------- classify ----------
def classify_rules(text: str, hint: str | None = None) -> dict:
    intent = hint or detect(text)
    cat = INTENT_CAT.get(intent, "其他")
    urgency = "高" if intent == "complaint" or URGENT.search(text) else "中" if cat != "其他" else "低"
    return {"intent": intent, "category": cat, "urgency": urgency, "mood": rule_mood(text),
            "summary": f"{cat}：{text.strip().replace(chr(10), ' ')[:48]}"}


def classify(db, text: str, hint: str | None = None) -> dict:
    cfg = llm.llm_config(db)
    if cfg:
        system = ("你是小店客服的分類器。只輸出一個 JSON 物件，欄位：intent（英文短詞）、"
                  f"category（{'/'.join(CATS)} 擇一）、urgency（{'/'.join(URGENCY)} 擇一）、mood（客人情緒：{'/'.join(MOODS)} 擇一）、summary（一句話，繁體中文，50 字內）。")
        try:
            m = re.search(r"\{.*\}", llm.complete(cfg, system, [{"role": "user", "content": text[:1000]}]), re.S)
            d = json.loads(m.group(0)) if m else {}
            if d.get("category") in CATS and d.get("urgency") in URGENCY and str(d.get("summary", "")).strip():
                return {"intent": str(d.get("intent", ""))[:30] or detect(text), "category": d["category"],
                        "urgency": d["urgency"], "summary": str(d["summary"]).strip()[:80],
                        "mood": d["mood"] if d.get("mood") in MOODS else rule_mood(text)}
        except (llm.LLMError, ValueError):
            pass  # invalid output or provider down: fall through to rules
    return classify_rules(text, hint)


# ---------- sheet sinks ----------
def _cell(v):
    v = "" if v is None else str(v)
    return "'" + v if v.startswith(("=", "+", "-", "@")) else v  # no spreadsheet formula injection


class CsvSheetSink:
    name = "csv"
    label = "CSV 檔（data/leads.csv）"

    def __init__(self, db):
        self.path = Path(env("SHEET_CSV_PATH") or Path(db.path if db.path != ":memory:" else "./data/x").parent / "leads.csv")

    def configured(self):
        return True

    def append(self, row: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(COLS)
            w.writerow([_cell(row.get(c)) for c in COLS])


class GoogleSheetsSink:
    name = "gsheets"
    label = "Google 試算表（Sheets API）"
    SCOPE = "https://www.googleapis.com/auth/spreadsheets"

    def __init__(self, db=None):
        pass

    def configured(self):
        return bool(env("GOOGLE_SHEETS_ID") and env("GOOGLE_SERVICE_ACCOUNT_JSON"))

    def _token(self) -> str:
        try:
            from google.auth.transport.requests import Request
            from google.oauth2 import service_account
        except ImportError as e:
            raise RuntimeError("需要安裝 google-auth 與 requests：pip install google-auth requests") from e
        raw = env("GOOGLE_SERVICE_ACCOUNT_JSON")
        info = json.loads(raw if raw.lstrip().startswith("{") else Path(raw).read_text(encoding="utf-8"))
        creds = service_account.Credentials.from_service_account_info(info, scopes=[self.SCOPE])
        creds.refresh(Request())
        return creds.token

    def append(self, row: dict):
        rng = env("GOOGLE_SHEETS_RANGE", "Sheet1!A1")
        r = httpx.post(f"https://sheets.googleapis.com/v4/spreadsheets/{env('GOOGLE_SHEETS_ID')}/values/{rng}:append",
                       params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                       json={"values": [[row.get(c, "") for c in COLS]]},
                       headers={"Authorization": f"Bearer {self._token()}"}, timeout=15)
        r.raise_for_status()


SINKS = [CsvSheetSink, GoogleSheetsSink]


# ---------- notifiers ----------
class OutboxNotifier:
    name = "outbox"
    label = "通知紀錄（沙盒，不會真的寄出）"

    def configured(self):
        return True

    def send(self, db, run_id, kind, to, subject, body):
        db.x("INSERT INTO outbox(run_id,kind,recipient,subject,body) VALUES(?,?,?,?,?)", (run_id, kind, to, subject, body))


class SmtpNotifier:
    name = "smtp"
    label = "Email（SMTP）"

    def configured(self):
        return bool(env("SMTP_HOST") and env("OWNER_EMAIL"))

    def send(self, db, run_id, kind, to, subject, body):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = env("SMTP_FROM") or env("SMTP_USER") or env("OWNER_EMAIL"), to, subject
        m.set_content(body)
        with smtplib.SMTP(env("SMTP_HOST"), int(env("SMTP_PORT", "587")), timeout=15) as s:
            s.starttls()
            if env("SMTP_USER"):
                s.login(env("SMTP_USER"), env("SMTP_PASSWORD"))
            s.send_message(m)


class TelegramNotifier:
    name = "telegram"
    label = "Telegram（老闆的聊天室）"

    def configured(self):
        return bool(env("TELEGRAM_BOT_TOKEN") and env("OWNER_TELEGRAM_CHAT_ID"))

    def send(self, db, run_id, kind, to, subject, body):
        httpx.post(f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/sendMessage",
                   json={"chat_id": env("OWNER_TELEGRAM_CHAT_ID"), "text": f"{subject}\n\n{body}"}, timeout=15).raise_for_status()


class LineNotifier:
    name = "line"
    label = "LINE（推播給老闆）"

    def configured(self):
        return bool(env("LINE_CHANNEL_ACCESS_TOKEN") and env("OWNER_LINE_USER_ID"))

    def send(self, db, run_id, kind, to, subject, body):
        httpx.post("https://api.line.me/v2/bot/message/push", headers={"Authorization": f"Bearer {env('LINE_CHANNEL_ACCESS_TOKEN')}"},
                   json={"to": env("OWNER_LINE_USER_ID"), "messages": [{"type": "text", "text": f"{subject}\n\n{body}"[:5000]}]},
                   timeout=15).raise_for_status()


class WebhookNotifier:
    name = "webhook"
    label = "Webhook（通用 JSON POST）"

    def configured(self):
        return bool(env("NOTIFY_WEBHOOK_URL"))

    def send(self, db, run_id, kind, to, subject, body):
        httpx.post(env("NOTIFY_WEBHOOK_URL"), json={"subject": subject, "body": body, "run_id": run_id}, timeout=15).raise_for_status()


NOTIFIERS = [OutboxNotifier, SmtpNotifier, TelegramNotifier, LineNotifier, WebhookNotifier]
DEFAULT_ON = {"csv", "outbox"}


def is_on(db, name: str) -> bool:
    return (db.get(f"auto_{name}") or ("1" if name in DEFAULT_ON else "0")) == "1"


def components(db) -> list[dict]:
    """For the admin page: every sink/notifier with its toggle and whether env config is present."""
    out = []
    for kind, group in (("sheet", SINKS), ("notify", NOTIFIERS)):
        for cls in group:
            o = cls(db) if kind == "sheet" else cls()
            out.append({"kind": kind, "name": o.name, "label": o.label, "on": is_on(db, o.name), "configured": o.configured()})
    return out


# ---------- run ----------
def _context(db, conv_id, text, event) -> dict:
    conv = db.one("SELECT channel FROM conversations WHERE id=?", (conv_id,)) or {"channel": "?"}
    ctx = {"source": conv["channel"], "conv_id": conv_id, "message": text, "hint": event.get("intent")}
    if event.get("kind") == "handoff":
        reason = event["reason"]
        # only complaints are worth an LLM call; medical text must never leave the server
        ctx.update(handoff=reason, hint=reason if reason in ("complaint", "order_status") else None, no_llm=reason != "complaint")
    if event.get("kind") == "lead":
        lead = db.one("SELECT * FROM leads WHERE id=?", (event["lead_id"],))
        ctx.update(name=lead["name"], contact=lead["contact"], product=lead["product"], quantity=lead["quantity"],
                   hint=lead["kind"], message=f"{lead['product']} × {lead['quantity']}（方便聯絡：{lead['contact_time']}）")
    return ctx


def run(db, conv_id: int, text: str, event: dict) -> int:
    return execute(db, _context(db, conv_id, text, event))


SECRET_ENV = ("TELEGRAM_BOT_TOKEN", "LINE_CHANNEL_ACCESS_TOKEN", "SMTP_PASSWORD", "NOTIFY_WEBHOOK_URL", "LLM_API_KEY",
              "TELEGRAM_WEBHOOK_SECRET", "CHATWOOT_WEBHOOK_TOKEN", "GOOGLE_SERVICE_ACCOUNT_JSON")


def safe_error(e: Exception) -> str:
    """Error text stored in pipeline_runs and shown in admin. httpx puts the full request URL into its messages, and the
    Telegram URL contains the bot token, so only the status code is kept for HTTP errors and known secrets are masked."""
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTPStatusError: HTTP {e.response.status_code}"
    msg = re.sub(r"/bot[^/\s'\"]+/", "/bot***/", str(e))
    for k in SECRET_ENV:
        v = env(k)
        if len(v) >= 6:
            msg = msg.replace(v, "***")
    return f"{type(e).__name__}: {msg[:120]}"


def execute(db, ctx: dict) -> int:
    """ctx: source, message, [conv_id, name, contact, product, quantity, hint]. Returns the run id."""
    run_id = db.x("INSERT INTO pipeline_runs(source,conv_id,text) VALUES(?,?,?)", (ctx["source"], ctx.get("conv_id"), ctx["message"]))
    steps: list[dict] = []

    def step(name, fn):
        try:
            fn()
            steps.append({"step": name, "ok": True})
            return True
        except Exception as e:  # noqa: BLE001 - one failing step must not stop the run
            steps.append({"step": name, "ok": False, "error": safe_error(e)})
            return False

    c = {}
    if ctx.get("no_llm"):
        c = classify_rules(ctx["message"], ctx.get("hint"))
    else:
        step("classify", lambda: c.update(classify(db, ctx["message"], ctx.get("hint"))))
    if not c:
        c = classify_rules(ctx["message"], ctx.get("hint"))
    row = {"time": now_local_iso(), "source": ctx["source"], "name": ctx.get("name", ""),
           "contact": ctx.get("contact", ""), "product": ctx.get("product", ""), "quantity": ctx.get("quantity", ""),
           "message": ctx["message"], **c}

    sheet = [step(f"sheet:{cls.name}", lambda o=cls(db): o.append(row)) for cls in SINKS
             if is_on(db, cls.name) and cls(db).configured()]
    subject = f"【{c['urgency']}】{c['category']}｜{row['name'] or ctx['source']}"
    body = "\n".join([c["summary"], "", f"來源：{ctx['source']}", f"聯絡：{row['contact'] or '未提供'}", f"內容：{ctx['message']}"])
    if ctx.get("handoff"):
        summary = c["summary"] if ctx["handoff"] == "complaint" else f"{REASON.get(ctx['handoff'], '轉真人')}：{ctx['message'].strip()[:48]}"
        link = f"{env('PUBLIC_URL', 'http://localhost:8000').rstrip('/')}/admin/conversations/{ctx['conv_id']}"
        subject = f"【需要真人】{db.get('shop_name')} · 客人 #{ctx['conv_id']} 情緒：{c.get('mood') or '一般'} · 摘要：{summary}"
        body = f"開啟對話 → {link}\n\n原因：{REASON.get(ctx['handoff'], '轉真人')}\n來源：{ctx['source']}\n客人說：{ctx['message']}"
    notified = [step(f"notify:{cls.name}", lambda o=cls(): o.send(db, run_id, "owner", "owner", subject, body))
                for cls in NOTIFIERS if is_on(db, cls.name) and cls().configured()]

    contact = row["contact"]
    if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", contact):  # customer auto-reply: sandbox outbox only unless SMTP is on
        reply = f"{row['name'] or '您好'}，我們已收到您的來信（{c['category']}），會盡快與您聯絡。\n\n— {db.get('shop_name')}"
        title = f"{db.get('shop_name')}：已收到您的訊息"
        step("auto-reply", lambda: OutboxNotifier().send(db, run_id, "customer", contact, title, reply))
        if is_on(db, "smtp") and SmtpNotifier().configured():
            step("auto-reply:smtp", lambda: SmtpNotifier().send(db, run_id, "customer", contact, title, reply))

    db.x("UPDATE pipeline_runs SET intent=?,category=?,urgency=?,summary=?,sheet_ok=?,notified_ok=?,steps=? WHERE id=?",
         (c["intent"], c["category"], c["urgency"], c["summary"], int(bool(sheet) and all(sheet)),
          int(bool(notified) and all(notified)), json.dumps(steps, ensure_ascii=False), run_id))
    return run_id
