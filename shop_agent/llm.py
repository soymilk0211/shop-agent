"""LLM providers using the shop owner's own key: OpenAI-compatible and Gemini REST."""
import httpx

HANDOFF_TOKEN = "[[HANDOFF]]"
TIMEOUT = 30.0


class LLMError(Exception):
    pass


def mask(key: str) -> str:
    if not key:
        return ""
    return key[:3] + "…" + key[-4:] if len(key) > 10 else "••••"


def effective(db) -> dict:
    """Admin-saved values win over env, env over built-in defaults."""
    from .config import env
    return {
        "api_key": db.get("llm_api_key") or env("LLM_API_KEY"),
        "provider": db.get("llm_provider") or env("LLM_PROVIDER", "openai"),
        "base_url": db.get("llm_base_url") or env("LLM_BASE_URL", "https://api.openai.com/v1"),
        "model": db.get("llm_model") or env("LLM_MODEL", "gpt-4o-mini"),
    }


def llm_config(db) -> dict | None:
    """None means DEMO MODE. A public demo (PUBLIC_DEMO=1) never calls a model, whatever key is configured."""
    from .config import env
    if env("PUBLIC_DEMO").lower() in ("1", "true", "yes"):
        return None
    c = effective(db)
    key, provider, base, model = c["api_key"], c["provider"], c["base_url"], c["model"]
    # Local servers such as Ollama need no key, but only count when explicitly pointed at localhost.
    local = provider == "openai" and any(h in base for h in ("localhost", "127.0.0.1"))
    if not key and not local:
        return None
    return {"provider": provider, "base_url": base.rstrip("/"), "api_key": key, "model": model}


def complete(cfg: dict, system: str, history: list[dict], temperature: float = 0.2, max_tokens: int | None = None,
             timeout: float = TIMEOUT) -> str:
    """history: [{role: 'user'|'assistant', content}]"""
    try:
        if cfg["provider"] == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['model']}:generateContent"
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in history],
            }
            body["generationConfig"] = {"temperature": temperature, **({"maxOutputTokens": max_tokens} if max_tokens else {})}
            r = httpx.post(url, json=body, headers={"x-goog-api-key": cfg["api_key"]}, timeout=timeout)
            r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        body = {"model": cfg["model"], "temperature": temperature, "messages": [{"role": "system", "content": system}] + history}
        if max_tokens:
            body["max_tokens"] = max_tokens
        headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg["api_key"] else {}
        r = httpx.post(cfg["base_url"] + "/chat/completions", json=body, headers=headers, timeout=timeout)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        raise LLMError(type(e).__name__) from e  # never include the response/headers (key leak)
