from fastapi.testclient import TestClient


def test_admin_requires_login(client):
    for p in ("/admin", "/admin/faq", "/admin/leads.csv", "/admin/settings", "/admin/conversations"):
        r = client.get(p, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/admin/login", p
    assert client.post("/admin/faq/new", data={"question": "q", "answer": "a"}, follow_redirects=False).status_code == 303


def test_login_wrong_password_and_forged_cookie(app):
    c = TestClient(app)
    assert "不正確" in c.post("/admin/login", data={"password": "nope"}).text
    c.cookies.set("admin", "9999999999.deadbeef")
    assert c.get("/admin", follow_redirects=False).status_code == 303


def test_login_lockout(app):
    c = TestClient(app)
    for _ in range(5):
        c.post("/admin/login", data={"password": "bad"})
    assert "過多" in c.post("/admin/login", data={"password": "demo"}).text


def test_password_env_and_demo_default_disabled_with_key(app, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "s3cret")
    c = TestClient(app)
    assert c.post("/admin/login", data={"password": "demo"}).status_code == 200
    assert c.post("/admin/login", data={"password": "s3cret"}, follow_redirects=False).status_code == 303
    monkeypatch.delenv("ADMIN_PASSWORD")
    monkeypatch.setenv("LLM_API_KEY", "sk-test-1234567890")
    assert "停用" in TestClient(app).post("/admin/login", data={"password": "demo"}).text


def test_faq_crud_affects_answers(admin, client, db):
    admin.post("/admin/faq/new", data={"question": "有賣寵物飼料嗎", "answer": "我們不賣寵物飼料。", "category": "x"})
    fid = db.one("SELECT id FROM faq WHERE category='x'")["id"]
    assert "不賣" in client.post("/api/chat", json={"session": "session-0002", "message": "寵物飼料"}).json()["reply"]
    admin.post(f"/admin/faq/{fid}", data={"question": "有賣寵物飼料嗎", "answer": "改成：有的。", "category": "x"})
    assert "改成" in client.post("/api/chat", json={"session": "session-0002", "message": "寵物飼料"}).json()["reply"]
    assert "有賣寵物飼料嗎" in admin.get("/admin/faq").text
    admin.post(f"/admin/faq/{fid}/delete")
    assert db.one("SELECT 1 FROM faq WHERE id=?", (fid,)) is None


def test_docs_edit_and_pages_render(admin):
    assert admin.post("/admin/docs/1", data={"title": "T", "body": "B"}, follow_redirects=False).status_code == 303
    for p in ("/admin", "/admin/docs", "/admin/docs/1", "/admin/faq/new", "/admin/leads", "/admin/conversations", "/admin/settings"):
        assert admin.get(p).status_code == 200, p
    assert admin.post("/admin/faq/new", data={"question": "", "answer": ""}).status_code == 400


def test_csv_export_and_formula_guard(admin, db):
    db.x("INSERT INTO leads(kind,product,quantity,name,contact,contact_time) VALUES('quote','紅玉','2','=HYPERLINK(1)','0900000000','週末')")
    r = admin.get("/admin/leads.csv")
    assert r.headers["content-type"].startswith("text/csv")
    assert "'=HYPERLINK(1)" in r.text and "紅玉" in r.text and r.text.splitlines()[0].count(",") == 7


def test_settings_key_masked_and_kept(admin, db):
    admin.post("/admin/settings", data={"llm_provider": "openai", "llm_api_key": "sk-abcdef1234567890"})
    html = admin.get("/admin/settings").text
    assert "sk-abcdef1234567890" not in html and "sk-…7890" in html
    admin.post("/admin/settings", data={"llm_provider": "openai", "llm_api_key": "", "business_hours": "全年無休"})
    assert db.get("llm_api_key") == "sk-abcdef1234567890" and db.get("business_hours") == "全年無休"


def test_public_pages(client):
    for p in ("/", "/chat", "/admin/login", "/healthz"):
        assert client.get(p).status_code == 200, p
