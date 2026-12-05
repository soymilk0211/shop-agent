import httpx

from shop_agent import llm
from tests.conftest import say


def fake(calls, payload, status=200):
    def post(url, **kw):
        calls.append((url, kw))
        return httpx.Response(status, json=payload, request=httpx.Request("POST", url))
    return post


def test_demo_mode_makes_no_network_calls(client, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    assert say(client, "運費多少")["reply"]


def test_openai_compatible_provider(client, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-x")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1/")
    monkeypatch.setenv("LLM_MODEL", "llama")
    calls = []
    monkeypatch.setattr(httpx, "post", fake(calls, {"choices": [{"message": {"content": "運費 NT$100，滿 1500 免運 [1]"}}]}))
    r = say(client, "運費多少")
    url, kw = calls[0]
    assert url == "https://api.groq.com/openai/v1/chat/completions"
    assert kw["headers"]["Authorization"] == "Bearer sk-x" and kw["json"]["model"] == "llama"
    assert "運費怎麼算" in kw["json"]["messages"][0]["content"]  # grounded on retrieved snippet
    assert r["reply"].startswith("運費 NT$100") and r["sources"]


def test_gemini_provider(client, monkeypatch, db):
    db.set("llm_provider", "gemini"); db.set("llm_api_key", "gk"); db.set("llm_model", "gemini-2.0-flash")
    calls = []
    monkeypatch.setattr(httpx, "post", fake(calls, {"candidates": [{"content": {"parts": [{"text": "週二至週日營業 [1]"}]}}]}))
    r = say(client, "營業時間")
    url, kw = calls[0]
    assert url.endswith("/models/gemini-2.0-flash:generateContent") and kw["headers"]["x-goog-api-key"] == "gk"
    assert "systemInstruction" in kw["json"] and r["reply"].startswith("週二")


def test_llm_handoff_token_and_failure_fallback(client, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-x")
    monkeypatch.setattr(httpx, "post", fake([], {"choices": [{"message": {"content": llm.HANDOFF_TOKEN}}]}))
    assert say(client, "運費多少")["handoff"]
    monkeypatch.setattr(httpx, "post", fake([], {}, status=500))
    r = say(client, "運費多少", sid="session-0009")  # provider down => demo engine answers
    assert "NT$" in r["reply"] and not r["handoff"]


def test_no_llm_call_when_nothing_retrieved(client, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-x")
    calls = []
    monkeypatch.setattr(httpx, "post", fake(calls, {}, status=500))
    assert say(client, "今天天氣如何")["handoff"]
    assert len(calls) == 1 and calls[0][1]["json"]["max_tokens"] == 50  # only the intent classifier; no answer call


def test_mask():
    assert llm.mask("sk-abcdef1234567890") == "sk-…7890" and llm.mask("") == "" and llm.mask("short") == "••••"
