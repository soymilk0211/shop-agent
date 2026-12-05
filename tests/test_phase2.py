import csv
import hashlib
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from shop_agent import kb, pipeline
from shop_agent.agent import handle
from .conftest import say


# ---------- knowledge base ----------
def test_chunking_overlap_and_sections():
    text = "# 標題一\n\n" + "\n\n".join(f"第{i}段。" + "茶" * 150 for i in range(6)) + "\n\n# 標題二\n\n結尾段落。"
    chunks = kb.chunk_text(text, size=400, overlap=60)
    assert len(chunks) >= 3 and all(len(c) <= 400 + 60 + 160 for _, c in chunks)
    assert chunks[0][0] == "標題一" and chunks[-1][0] == "標題二"
    assert chunks[1][1][:20] in chunks[0][1] + chunks[1][1]  # overlap carried over


def test_csv_import_one_chunk_per_row(db):
    did = kb.add_doc(db, "目錄", "x.csv", "品名,價格,說明\n甲茶,NT$100,好喝\n乙茶,NT$200,\n".encode())
    rows = db.q("SELECT * FROM kb_chunks WHERE doc_id=?", (did,))
    assert [r["text"] for r in rows] == ["品名：甲茶｜價格：NT$100｜說明：好喝", "品名：乙茶｜價格：NT$200"]
    assert rows[0]["section"] == "第 1 列：甲茶"


def tiny_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, x)


def test_pdf_extraction(db):
    pytest.importorskip("pypdf")
    did = kb.add_doc(db, "pdf", "a.pdf", tiny_pdf("Oolong storage guide"))
    assert "Oolong storage guide" in db.q("SELECT text FROM kb_chunks WHERE doc_id=?", (did,))[0]["text"]


def test_upload_rejects_bad_type_and_delete_cascades(admin, db):
    r = admin.post("/admin/kb/upload", files={"file": ("a.exe", b"x")}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    admin.post("/admin/kb/upload", files={"file": ("n.md", "# 新品\n\n櫻花烏龍限定，NT$888。".encode())})
    did = db.one("SELECT id FROM kb_docs WHERE title='n.md'")["id"]
    assert "櫻花烏龍" in admin.get("/admin/kb?q=櫻花烏龍").text
    admin.post(f"/admin/kb/{did}/delete")
    assert not db.q("SELECT 1 FROM kb_chunks WHERE doc_id=?", (did,))


def test_answer_has_citations(client):
    j = say(client, "梨山高冷茶多少錢")
    assert "[1]" in j["reply"] and j["sources"]
    s = j["sources"][0]
    assert set(s) == {"title", "snippet", "doc_id", "chunk"} and "梨山" in s["snippet"] and s["doc_id"]


def test_seeded_kb(db):
    assert {d["kind"] for d in kb.list_docs(db)} == {"csv", "md"} and len(db.q("SELECT 1 FROM kb_chunks")) > 10


# ---------- automation ----------
def test_pipeline_lead_to_sheet_and_outbox(client, db, tmp_path):
    for t in ("我想詢價", "紅玉紅茶", "3 罐", "王先生", "buyer@example.com", "平日下午"):
        say(client, t, "sess-pipe-1")
    run = db.one("SELECT * FROM pipeline_runs")
    assert (run["category"], run["sheet_ok"], run["notified_ok"]) == ("詢價", 1, 1) and run["source"] == "web"
    rows = list(csv.DictReader(open(tmp_path / "leads.csv", encoding="utf-8-sig")))
    assert rows[0]["name"] == "王先生" and rows[0]["product"] == "紅玉紅茶"
    kinds = {o["kind"] for o in db.q("SELECT kind FROM outbox")}
    assert kinds == {"owner", "customer"}  # sandbox: owner notice + auto-reply to the customer's email


def test_complaint_triggers_run_with_high_urgency(client, db):
    say(client, "我收到的茶葉發霉了，很失望")
    r = db.one("SELECT * FROM pipeline_runs")
    assert (r["category"], r["urgency"]) == ("客訴", "高")


def test_failing_notifier_is_isolated(client, db, monkeypatch):
    monkeypatch.setenv("NOTIFY_WEBHOOK_URL", "https://hook.invalid/x")
    db.set("auto_webhook", "1")

    def boom(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(httpx, "post", boom)
    j = say(client, "我要投訴，寄錯了")
    assert j["handoff"]  # chat still works
    r = db.one("SELECT * FROM pipeline_runs")
    steps = {s["step"]: s for s in json.loads(r["steps"])}
    assert steps["notify:webhook"]["ok"] is False and "ConnectError" in steps["notify:webhook"]["error"]
    assert steps["notify:outbox"]["ok"] and steps["sheet:csv"]["ok"] and r["notified_ok"] == 0
    assert db.q("SELECT 1 FROM outbox")  # the other notifier still delivered


def test_csv_sheet_escapes_formulas(db):
    pipeline.CsvSheetSink(db).append({"name": "=HYPERLINK(1)", "time": "t"})
    assert "'=HYPERLINK(1)" in pipeline.CsvSheetSink(db).path.read_text(encoding="utf-8-sig")


def test_google_sheets_request_shape(db, monkeypatch):
    monkeypatch.setenv("GOOGLE_SHEETS_ID", "sheet123")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setattr(pipeline.GoogleSheetsSink, "_token", lambda self: "tok")
    seen = {}

    def fake(url, **kw):
        seen.update(url=url, **kw)
        return httpx.Response(200, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", fake)
    pipeline.GoogleSheetsSink().append({"name": "A", "summary": "s"})
    assert seen["url"] == "https://sheets.googleapis.com/v4/spreadsheets/sheet123/values/Sheet1!A1:append"
    assert seen["params"]["valueInputOption"] == "RAW" and seen["headers"]["Authorization"] == "Bearer tok"
    assert len(seen["json"]["values"][0]) == len(pipeline.COLS) and seen["json"]["values"][0][2] == "A"


def test_llm_classifier_validated(db, monkeypatch):
    db.set("llm_api_key", "k")
    monkeypatch.setattr("shop_agent.llm.complete", lambda *a: '好的 {"intent":"x","category":"批發","urgency":"高","summary":"咖啡廳詢問"}')
    assert pipeline.classify(db, "hi")["category"] == "批發"
    monkeypatch.setattr("shop_agent.llm.complete", lambda *a: '{"category":"亂寫","urgency":"高","summary":"s"}')
    assert pipeline.classify(db, "我要投訴")["category"] == "客訴"  # invalid output falls back to rules


def test_inquiry_form_triggers_pipeline(client, db):
    assert client.get("/inquiry").status_code == 200
    bad = client.post("/inquiry", data={"name": "A", "contact": "nope", "message": "hi"})
    assert "聯絡方式格式" in bad.text and not db.q("SELECT 1 FROM pipeline_runs")
    ok = client.post("/inquiry", data={"name": "陳小姐", "contact": "a@example.com", "category": "批發", "message": "想了解咖啡廳批發，很急"})
    assert "已收到" in ok.text
    r = db.one("SELECT * FROM pipeline_runs")
    assert (r["source"], r["category"], r["urgency"]) == ("form", "批發", "高")
    assert db.one("SELECT 1 FROM outbox WHERE kind='customer' AND recipient='a@example.com'")
    client.post("/inquiry", data={"name": "bot", "contact": "a@example.com", "message": "x", "website": "spam"})
    assert len(db.q("SELECT 1 FROM pipeline_runs")) == 1  # honeypot


def test_inquiry_form_quote_category_maps_to_quote_intent(client, db):
    ok = client.post("/inquiry", data={"name": "王先生", "contact": "a@example.com", "category": "詢價", "message": "這個多少錢"})
    assert "已收到" in ok.text
    r = db.one("SELECT * FROM pipeline_runs")
    assert r["intent"] == "quote" and r["intent"] != "restock"
    assert r["category"] == "詢價"


def test_detect_group_buy_is_wholesale():
    from shop_agent.intents import detect
    assert detect("我們公司想團購 20 組") == "wholesale"


def test_automation_page_and_toggle(admin, db):
    say(admin, "我要投訴")
    html = admin.get("/admin/automation").text
    assert "通知紀錄" in html and "沙盒" in html and "客訴" in html
    assert admin.get("/admin/automation/sheet.csv").status_code == 200
    admin.post("/admin/automation", data={"auto_csv": "on"})
    assert db.get("auto_outbox") == "0" and pipeline.is_on(db, "csv")


# ---------- chatwoot ----------
CW = {"CHATWOOT_BASE_URL": "https://cw.example.com", "CHATWOOT_INBOX_IDENTIFIER": "inbox1", "CHATWOOT_WEBHOOK_TOKEN": "tok123"}


@pytest.fixture
def cw(monkeypatch):
    for k, v in CW.items():
        monkeypatch.setenv(k, v)
    calls = []

    def fake(url, json=None, **kw):
        calls.append((url, json))
        body = {"source_id": "src-1"} if url.endswith("/contacts") else {"id": 77}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", fake)
    return calls


def test_chatwoot_disabled_by_default(client, db):
    say(client, "找真人")
    assert client.post("/webhook/chatwoot?token=x", json={}).status_code == 404


def test_chatwoot_handoff_creates_and_mirrors(client, db, cw):
    say(client, "我要找真人", "sess-cw-0001")
    base = "https://cw.example.com/public/api/v1/inboxes/inbox1/contacts"
    assert [c[0] for c in cw[:3]] == [base, base + "/src-1/conversations", base + "/src-1/conversations/77/messages"]
    sent = [c[1]["content"] for c in cw if c[0].endswith("/messages")]
    assert sent[0] == "我要找真人" and sent[1].startswith("【機器人】")
    n = len(cw)
    say(client, "還在嗎", "sess-cw-0001")  # mapping is reused: no new contact, only the new messages
    assert not [c for c in cw[n:] if c[0] == base] and len([c for c in cw[n:] if c[0].endswith("/messages")]) == 2


def test_chatwoot_mirror_all_flag(client, db, cw):
    say(client, "運費怎麼算", "sess-cw-0002")
    assert not cw
    db.set("chatwoot_mirror_all", "1")
    say(client, "運費怎麼算", "sess-cw-0002")
    assert cw


def test_chatwoot_webhook_relay_and_token(client, db, cw):
    say(client, "找真人", "sess-cw-0003")
    ev = {"event": "message_created", "message_type": "outgoing", "private": False, "content": "您好，我是店長", "conversation": {"id": 77}}
    assert client.post("/webhook/chatwoot?token=wrong", json=ev).status_code == 403
    assert client.post("/webhook/chatwoot", json=ev).status_code == 403
    assert client.post("/webhook/chatwoot?token=tok123", json={**ev, "private": True}).status_code == 200
    assert not db.q("SELECT 1 FROM messages WHERE role='human'")  # private notes ignored
    assert client.post("/webhook/chatwoot?token=tok123", json=ev).status_code == 200
    conv = db.one("SELECT * FROM conversations WHERE external_id='sess-cw-0003'")
    assert conv["human_taken_over"] == 1
    poll = client.get("/api/chat/sess-cw-0003/messages?after=0").json()["messages"]
    assert poll[0]["text"] == "您好，我是店長"
    assert say(client, "謝謝", "sess-cw-0003")["reply"] is None  # bot stays quiet


# ---------- human reply polling ----------
def test_human_reply_polling(client, admin, db):
    say(client, "找真人", "sess-poll-01")
    cid = db.one("SELECT id FROM conversations WHERE external_id='sess-poll-01'")["id"]
    admin.post(f"/admin/conversations/{cid}/reply", data={"text": "稍等，我來處理"})
    m = client.get("/api/chat/sess-poll-01/messages?after=0").json()["messages"]
    assert [x["text"] for x in m] == ["稍等，我來處理"]
    assert client.get(f"/api/chat/sess-poll-01/messages?after={m[0]['id']}").json()["messages"] == []
