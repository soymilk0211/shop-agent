from shop_agent import agent
from shop_agent.intents import detect
from shop_agent.retrieval import get_index, tokenize
from tests.conftest import say


def test_tokenize_bigrams_and_english():
    assert "運費" in tokenize("請問運費多少") and "ab12" in tokenize("AB12 ok")


def test_retrieval_ranks_correct_faq(db):
    ix = get_index(db)
    for q, expect in [("運費多少", "運費"), ("你們幾點營業", "營業時間"), ("烏龍怎麼泡", "泡"), ("可以退貨嗎", "退貨"), ("怎麼付款", "付款")]:
        assert expect in ix.search(q, 1)[0][0]["title"], q


def test_intents():
    assert detect("我要找真人客服") == "human"
    assert detect("東西破損了我要客訴") == "complaint"
    assert detect("我的訂單進度到哪了") == "order_status"
    assert detect("咖啡廳想批發") == "wholesale"
    assert detect("我想詢價") == "quote"
    assert detect("運費多少") == "faq"


def test_answer_cites_source(client):
    r = say(client, "運費多少")
    assert "NT$" in r["reply"] and r["sources"] and not r["handoff"]


def test_low_confidence_hands_off(client, db):
    r = say(client, "你們有賣咖啡豆嗎")
    assert r["handoff"] and "10:00" in r["reply"]
    assert db.one("SELECT needs_human FROM conversations")["needs_human"] == 1


def test_lead_flow_end_to_end_with_validation(client, db):
    assert say(client, "我想詢價")["chips"]
    say(client, "梨山高冷茶")
    assert "數量" in say(client, "很多")["reply"]  # no digits => re-ask
    say(client, "3 罐")
    say(client, "王小明")
    assert "格式" in say(client, "abc")["reply"]
    assert "格式" in say(client, "12345")["reply"]
    assert "時段" in say(client, "0900-000-000")["reply"]
    assert "已收到" in say(client, "平日下午")["reply"]
    lead = db.one("SELECT * FROM leads")
    assert (lead["product"], lead["quantity"], lead["name"], lead["contact"], lead["contact_time"]) == ("梨山高冷茶", "3 罐", "王小明", "0900000000", "平日下午")


def test_contact_validation():
    n = agent.normalize_contact
    assert n("0912-345-678") == "0912345678" and n("+886 912 345 678") == "0912345678"
    assert n("a@example.com") == "a@example.com" and n("LINE: my.id") == "LINE:my.id"
    assert n("hello") is None and n("a@b") is None


def test_wholesale_flow_and_cancel(client, db):
    assert "批發" in say(client, "我是咖啡廳想批發")["reply"]
    say(client, "取消")
    assert db.one("SELECT state FROM conversations")["state"] == "{}"
    assert db.one("SELECT COUNT(*) n FROM leads")["n"] == 0


def test_human_request_handoff(client):
    r = say(client, "我要真人")
    assert r["handoff"]


def test_human_takeover_stops_bot(client, admin, db):
    say(client, "運費多少")
    cid = db.one("SELECT id FROM conversations")["id"]
    admin.post(f"/admin/conversations/{cid}/reply", data={"text": "您好，我是店家"})
    assert say(client, "運費多少")["reply"] is None
    poll = client.get("/api/chat/session-0001/messages?after=0").json()["messages"]
    assert poll[0]["text"] == "您好，我是店家"
    admin.post(f"/admin/conversations/{cid}/release")
    assert say(client, "運費多少")["reply"]


def test_chat_input_validation(client):
    assert client.post("/api/chat", json={"session": "x", "message": "hi"}).status_code == 400
    assert client.post("/api/chat", json={"session": "session-0001", "message": "  "}).status_code == 400
