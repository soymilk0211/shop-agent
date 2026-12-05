import httpx
import pytest

from shop_agent import intents
from tests.test_llm import fake


@pytest.fixture(autouse=True)
def fresh_cache():
    intents._CACHE.clear()


def reply(intent, conf=0.9):
    return {"choices": [{"message": {"content": f'{{"intent": "{intent}", "confidence": {conf}}}'}}]}


def test_low_confidence_uses_llm(db, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    calls = []
    monkeypatch.setattr(httpx, "post", fake(calls, reply("order_status")))
    assert intents.detect_llm(db, "那個東西咧") == "order_status"
    kw = calls[0][1]
    assert kw["json"]["temperature"] == 0 and kw["json"]["max_tokens"] == 50 and kw["timeout"] == 5.0
    intents.detect_llm(db, "那個 東西咧！")  # same normalized text: cached
    assert len(calls) == 1


def test_high_confidence_skips_llm(db, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert intents.detect_llm(db, "我的東西寄出了嗎") == "order_status"


@pytest.mark.parametrize("resp", [fake([], {}, status=500), fake([], reply("bogus")), fake([], reply("stock", 0.2)),
                                  fake([], {"choices": [{"message": {"content": "no json"}}]})])
def test_llm_failure_falls_back_to_rules(db, monkeypatch, resp):
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(httpx, "post", resp)
    assert intents.detect_llm(db, "今天天氣如何") == "faq"


def test_no_key_never_calls(db, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert intents.detect_llm(db, "今天天氣如何") == "faq"


def test_clinic_medical_never_reaches_llm(clinic, monkeypatch):
    from fastapi.testclient import TestClient
    from tests.conftest import say
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert say(TestClient(clinic), "牙齦流血怎麼辦")["reply"]
