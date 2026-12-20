"""Optional model calls (Gemini, or an OpenAI-compatible API). Keys come only from environment variables / .env.

The model is used for two jobs: reading text from scans and photos, and proposing field values as JSON.
Every value it proposes is checked afterwards (app/grounding.py and app/checks.py); nothing it says is trusted as-is.
"""

from __future__ import annotations

import base64
import json
import os

import httpx

TIMEOUT = 90.0


def provider() -> str | None:
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    return None


def model() -> str:
    return os.getenv("LLM_MODEL") or ("gemini-3.5-flash-lite" if provider() == "gemini" else "gpt-4o-mini")


def call(system: str, text: str, json_mode: bool = False, file: tuple[bytes, str] | None = None) -> str:
    """One request. `file` is (bytes, mime type) for an image or PDF the model should look at."""
    p = provider()
    if p == "gemini":
        parts: list[dict] = []
        if file:
            parts.append({"inlineData": {"mimeType": file[1], "data": base64.b64encode(file[0]).decode()}})
        parts.append({"text": text})
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0, **({"responseMimeType": "application/json"} if json_mode else {})},
        }
        r = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model()}:generateContent",
            headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
            json=body,
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        return "".join(part.get("text", "") for part in r.json()["candidates"][0]["content"]["parts"])
    if p == "openai":
        content: list[dict] = [{"type": "text", "text": text}]
        if file:
            if not file[1].startswith("image/"):
                raise RuntimeError("This provider can only read images, not PDFs.")
            url = f"data:{file[1]};base64,{base64.b64encode(file[0]).decode()}"
            content.insert(0, {"type": "image_url", "image_url": {"url": url}})
        base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        body = {
            "model": model(),
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            **({"response_format": {"type": "json_object"}} if json_mode else {}),
        }
        r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}, json=body, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    raise RuntimeError("No model key configured.")


def call_json(system: str, text: str, file: tuple[bytes, str] | None = None) -> dict:
    raw = call(system, text, json_mode=True, file=file).strip()
    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    return json.loads(raw)


def describe_error(e: Exception) -> str:
    """A short, key-free reason for a failed model call."""
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        try:
            msg = e.response.json().get("error", {}).get("message", "")
        except Exception:
            msg = ""
        hints = {400: "the key or request was rejected", 401: "the key is not valid", 403: "the key is not allowed to use this API",
                 404: "the model name was not found; check LLM_MODEL", 429: "rate limit or free quota reached; wait a minute"}
        return f"HTTP {code}: {hints.get(code, 'the model service returned an error')}" + (f" ({msg[:160]})" if msg else "")
    if isinstance(e, httpx.TimeoutException):
        return "the model took too long to answer"
    if isinstance(e, httpx.TransportError):
        return "could not reach the model service; check the internet connection"
    if isinstance(e, (json.JSONDecodeError, KeyError, IndexError)):
        return "the model's reply was not in the expected format"
    return str(e) or type(e).__name__


if __name__ == "__main__":
    import sys

    if provider() is None:
        print("No key found. Put GEMINI_API_KEY=... in the .env file in the project folder, then run this again.")
        sys.exit(1)
    print(f"Provider: {provider()} · model: {model()} · testing…")
    try:
        print("OK. The model replied:", call("Reply in one word.", "Say ready.").strip()[:40])
    except Exception as e:
        print("FAILED:", describe_error(e))
        sys.exit(1)
