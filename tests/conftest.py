import pytest
from fastapi.testclient import TestClient

from shop_agent.main import create_app


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in ("LLM_API_KEY", "ADMIN_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET",
              "LINE_CHANNEL_SECRET", "LINE_CHANNEL_ACCESS_TOKEN", "LLM_BASE_URL", "LLM_PROVIDER", "LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SHOP_PROFILE", "tea")  # phase 1-2 tests were written against the tea demo; phase 3 tests pick their own
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "t.db"))


def profile_app(tmp_path, monkeypatch, name):
    monkeypatch.setenv("SHOP_PROFILE", name)
    return create_app(str(tmp_path / f"{name}.db"))


@pytest.fixture
def shop(tmp_path, monkeypatch):
    return profile_app(tmp_path, monkeypatch, "shop")


@pytest.fixture
def clinic(tmp_path, monkeypatch):
    return profile_app(tmp_path, monkeypatch, "clinic")


@pytest.fixture
def db(app):
    return app.state.db


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def admin(app):
    c = TestClient(app)
    assert c.post("/admin/login", data={"password": "demo"}, follow_redirects=False).status_code == 303
    return c


def say(client, text, sid="session-0001"):
    r = client.post("/api/chat", json={"session": sid, "message": text})
    assert r.status_code == 200
    return r.json()
