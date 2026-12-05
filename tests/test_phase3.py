import json

import httpx
import pytest
from fastapi.testclient import TestClient

from shop_agent import datasource, llm, profiles, unanswered
from .conftest import say


def chat(app, text, sid="session-0001"):
    return say(TestClient(app), text, sid)


def sess(app):
    c = TestClient(app)
    return lambda t, sid="session-0001": say(c, t, sid)


# ---------- profiles ----------
def test_default_profile_is_shop(shop):
    db = shop.state.db
    assert profiles.active(db) == "shop" and db.get("shop_name") == "霧島小舖"
    assert "霧島小舖" in TestClient(shop).get("/").text


def test_profile_switch_via_admin_and_demo_page(shop):
    c = TestClient(shop)
    assert c.post("/demo/profile", data={"name": "clinic"}, follow_redirects=False).status_code == 303
    assert profiles.active(shop.state.db) == "clinic" and "晨光牙醫診所" in c.get("/").text
    c.post("/admin/login", data={"password": "demo"})
    c.post("/admin/settings", data={"profile": "shop"})
    assert profiles.active(shop.state.db) == "shop" and shop.state.db.one("SELECT 1 FROM faq WHERE question LIKE '%運費%'")
    assert c.post("/demo/profile", data={"name": "nope"}).status_code == 400


def test_profile_switch_needs_demo_mode_or_login(shop, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "s3cret")
    assert TestClient(shop).post("/demo/profile", data={"name": "clinic"}).status_code == 403


# ---------- stock ----------
def test_stock_in_stock_with_source_row(shop):
    r = sess(shop)("玫瑰精華還有貨嗎？")
    assert "玫瑰保濕精華 30ml 目前還有 12 瓶" in r["reply"] and not r["handoff"]
    title = r["sources"][0]["title"]
    assert "inventory.csv" in title and "第 2 列" in title and "更新於" in title


def test_stock_out_of_stock_restock_date_and_notify_lead(shop):
    say_ = sess(shop)
    r = say_("積雪草面膜有貨嗎")
    assert "缺貨" in r["reply"] and "12/12" in r["reply"] and "補貨時通知我" in r["chips"]
    assert "聯絡方式" in say_("補貨時通知我")["reply"]
    assert "格式" in say_("abc")["reply"]
    assert "通知您" in say_("0900-000-000")["reply"]
    lead = shop.state.db.one("SELECT * FROM leads")
    assert (lead["kind"], lead["contact"]) == ("restock", "0900000000") and "面膜" in lead["product"]


def test_stock_ambiguous_variant_asks_with_chips_then_resolves(shop):
    say_ = sess(shop)
    r = say_("洗面乳還有嗎")
    assert "哪一款" in r["reply"] and "溫和胺基酸洗面乳 100ml" in r["chips"] and not r["sources"]
    r = say_("溫和胺基酸洗面乳 100ml")
    assert "還有 25 瓶" in r["reply"]


def test_stock_csv_reread_on_change(shop):
    say_ = sess(shop)
    path = datasource.get(shop.state.db).path("inventory")
    path.write_text(path.read_text(encoding="utf-8").replace("SK-001,玫瑰保濕精華,30ml,880,12", "SK-001,玫瑰保濕精華,30ml,880,7"), encoding="utf-8")
    assert "還有 7 瓶" in say_("玫瑰精華還有貨嗎")["reply"]


# ---------- orders ----------
def test_order_requires_verification_step_by_step(shop):
    say_ = sess(shop)
    assert "訂單編號" in say_("我的訂單出貨了沒？")["reply"]
    assert "後四碼" in say_("KS-10231")["reply"]
    r = say_("0188")
    assert "已出貨" in r["reply"] and "TC0000000001" in r["reply"] and "黑貓" in r["reply"]
    assert "orders.csv" in r["sources"][0]["title"] and "第 2 列" in r["sources"][0]["title"]


def test_order_statuses(shop):
    say_ = sess(shop)
    assert "備貨" in say_("查訂單 KS-10232 後四碼 0245", "session-aaaa1")["reply"]
    assert "尚未收到款項" in say_("KS-10233 0377", "session-aaaa2")["reply"]


def test_order_wrong_last4_and_unknown_id_are_indistinguishable(shop):
    say_ = sess(shop)
    wrong = say_("KS-10231 後四碼 9999", "session-bbbb1")["reply"]
    unknown = say_("KS-99999 後四碼 0188", "session-bbbb2")["reply"]
    assert wrong == unknown and "查不到" in wrong
    for leak in ("王小姐", "已出貨", "TC0000000001"):
        assert leak not in wrong


def test_order_attempt_limit_even_for_correct_answer(shop):
    say_ = sess(shop)
    for _ in range(5):
        assert "查不到" in say_("KS-10231 9999")["reply"]
    r = say_("KS-10231 0188")
    assert r["handoff"] and "已出貨" not in r["reply"] and "王小姐" not in r["reply"]


# ---------- handoff + owner notification ----------
def test_angry_message_hands_off_and_notifies_owner(shop):
    db = shop.state.db
    r = sess(shop)("等一個禮拜了還沒收到，很扯")
    assert r["handoff"] and "30 分鐘" in r["reply"]
    o = db.one("SELECT * FROM outbox WHERE kind='owner'")
    assert o["subject"].startswith("【需要真人】霧島小舖 · 客人 #1 情緒：生氣 · 摘要：")
    assert "/admin/conversations/1" in o["body"] and db.one("SELECT needs_human FROM conversations")["needs_human"] == 1


def test_human_request_and_cannot_answer_also_notify(shop):
    say_ = sess(shop)
    say_("我要找真人", "session-cccc1")
    say_("你們有賣咖啡豆嗎", "session-cccc2")
    subjects = [o["subject"] for o in shop.state.db.q("SELECT subject FROM outbox WHERE kind='owner'")]
    assert len(subjects) == 2 and all(s.startswith("【需要真人】") for s in subjects)
    assert "情緒：一般" in subjects[0]


# ---------- unanswered ----------
def test_unanswered_grouping_and_add_to_faq(shop):
    say_ = sess(shop)
    for i, t in enumerate(["你們有賣咖啡豆嗎", "有沒有咖啡豆", "咖啡豆有賣嗎", "今天天氣如何"]):
        say_(t, f"session-dddd{i}")
    db = shop.state.db
    gs = unanswered.groups(db)
    assert [g["count"] for g in gs][0] == 3 and len(gs) == 2
    admin = TestClient(shop)
    admin.post("/admin/login", data={"password": "demo"})
    page = admin.get("/admin/unanswered").text
    assert "加入 FAQ" in page and "/admin/faq/new?question=" in page
    assert "咖啡豆" in admin.get("/admin/faq/new?question=有賣咖啡豆嗎").text
    admin.post("/admin/faq/new", data={"question": "有賣咖啡豆嗎？", "answer": "目前沒有販售咖啡豆，只賣保養品與衣物。", "category": "商品"})
    assert all(g["covered"] for g in unanswered.groups(db) if "咖啡豆" in g["text"])
    assert "沒有販售咖啡豆" in say_("有賣咖啡豆嗎", "session-dddd9")["reply"]


def test_weekly_export(shop):
    sess(shop)("你們有賣咖啡豆嗎")
    admin = TestClient(shop)
    admin.post("/admin/login", data={"password": "demo"})
    md = admin.get("/admin/unanswered/export.md")
    assert "咖啡豆" in md.text and md.headers["content-type"].startswith("text/markdown")
    assert "question,count" in admin.get("/admin/unanswered/export.csv").text
    assert TestClient(shop).get("/admin/unanswered/export.csv", follow_redirects=False).status_code == 303


# ---------- clinic ----------
@pytest.mark.parametrize("q", ["牙齦流血怎麼辦", "可以吃止痛藥嗎", "這樣要不要拔牙"])
def test_clinic_medical_question_never_reaches_llm_and_hands_off(clinic, monkeypatch, q):
    db = clinic.state.db
    db.set("llm_api_key", "sk-test")  # LLM mode on
    calls = []
    monkeypatch.setattr(llm, "complete", lambda *a, **k: calls.append(a) or "x")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: calls.append(a))
    r = chat(clinic, q)
    assert calls == [] and r["handoff"] and "醫護人員" in r["reply"]
    o = db.one("SELECT * FROM outbox WHERE kind='owner'")
    assert o["subject"].startswith("【需要真人】晨光牙醫診所") and "醫療相關" in o["subject"]


def test_clinic_urgent_advises_phone_or_emergency(clinic):
    r = chat(clinic, "拔完牙血一直流不止，腫脹")
    assert r["handoff"] and "119" in r["reply"] and "致電診所" in r["reply"]


def test_clinic_admin_question_answered_with_citation(clinic):
    for q, expect in [("洗牙多少錢", "1,200"), ("怎麼預約", "預約"), ("初診要帶什麼", "身分證"), ("有停車位嗎", "停車")]:
        r = chat(clinic, q)
        assert expect in r["reply"] and r["sources"] and not r["handoff"], q


def test_clinic_has_no_order_lookup(clinic):
    assert "KS-" not in chat(clinic, "查訂單 KS-10231 0188")["reply"]


# ---------- Google Sheets source ----------
def test_google_sheets_request_shape_and_use(shop, monkeypatch):
    db = shop.state.db
    db.set("data_source", "gsheets"); db.set("data_sheet_id", "SHEET123")
    db.set("data_tab_inventory", "庫存"); db.set("data_tab_orders", "訂單")
    monkeypatch.setenv("DATA_SHEET_API_KEY", "pk-test")
    inv = [["sku", "name", "variant", "price", "stock", "restock_date", "note"], ["A1", "測試精華", "30ml", "500", "3"]]
    calls = []

    class R:
        def raise_for_status(self): pass
        def json(self): return {"values": inv}

    monkeypatch.setattr(httpx, "get", lambda url, **kw: calls.append((url, kw)) or R())
    r = chat(shop, "測試精華還有貨嗎")
    url, kw = calls[0]
    assert url == "https://sheets.googleapis.com/v4/spreadsheets/SHEET123/values/%E5%BA%AB%E5%AD%98"
    assert kw["params"] == {"key": "pk-test"}
    assert "還有 3 瓶（數量不多）" in r["reply"] and "分頁「庫存」" in r["sources"][0]["title"] and "第 2 列" in r["sources"][0]["title"]


def test_google_sheets_failure_is_a_handoff_not_stale_data(shop, monkeypatch):
    db = shop.state.db
    db.set("data_source", "gsheets"); db.set("data_sheet_id", "S")
    monkeypatch.setenv("DATA_SHEET_API_KEY", "k")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    assert chat(shop, "玫瑰精華還有貨嗎")["handoff"]


# ---------- admin data page ----------
def test_admin_data_page_and_csv_upload(shop):
    admin = TestClient(shop)
    admin.post("/admin/login", data={"password": "demo"})
    page = admin.get("/admin/data").text
    assert "玫瑰保濕精華" in page and "KS-10231" in page and "最後同步" in page and "Google 試算表設定" in page
    bad = admin.post("/admin/data/upload", data={"table": "inventory"}, files={"file": ("x.csv", "a,b\n1,2\n".encode())}, follow_redirects=False)
    assert "error=" in bad.headers["location"] and "玫瑰保濕精華" in admin.get("/admin/data").text
    good = "sku,name,variant,price,stock,restock_date,note\nZ1,新品乳液,50ml,300,9,,\n"
    admin.post("/admin/data/upload", data={"table": "inventory"}, files={"file": ("x.csv", good.encode())})
    assert "還有 9 瓶" in chat(shop, "新品乳液有貨嗎")["reply"]


def test_data_pages_require_login(shop):
    c = TestClient(shop)
    for p in ("/admin/data", "/admin/unanswered"):
        assert c.get(p, follow_redirects=False).status_code == 303
    assert c.post("/admin/data/upload", data={"table": "orders"}, files={"file": ("x.csv", b"x")}, follow_redirects=False).status_code == 303


def test_local_day_bounds_taipei():
    from datetime import datetime, timezone
    from shop_agent.config import local_day_bounds
    t0, t1 = local_day_bounds(datetime(2026, 12, 5, 16, 30, tzinfo=timezone.utc))  # 12/06 00:30 Taipei
    assert (t0, t1) == ("2026-12-05 16:00:00", "2026-12-06 16:00:00")
    t0, t1 = local_day_bounds(datetime(2026, 12, 5, 15, 59, 59, tzinfo=timezone.utc))
    assert (t0, t1) == ("2026-12-04 16:00:00", "2026-12-05 16:00:00")


def test_today_counts_use_local_midnight(db):
    from datetime import datetime, timezone
    from shop_agent.config import local_day_bounds
    for ts in ("2026-12-05 15:59:59", "2026-12-05 16:00:01"):
        db.x("INSERT INTO leads(name,created) VALUES('t',?)", (ts,))
    t0, t1 = local_day_bounds(datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc))  # 12/06 04:00 Taipei
    n = db.one("SELECT COUNT(*) n FROM leads WHERE created >= ? AND created < ?", (t0, t1))["n"]
    assert n == 1  # only the 16:00:01 UTC row is on Taipei's 12/06
