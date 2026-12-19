"""services/gemini_client.py - minimal server-side Gemini REST helper (zero extra dependencies).

Reads `GEMINI_API_KEY` (or `Gemini_api_key`) from the environment only. Never logs the key
or prompt/image content.
"""
import base64
import logging
import os

import httpx

log = logging.getLogger("dawa.gemini")
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


def gemini_api_key() -> str:
    for name in ("GEMINI_API_KEY", "Gemini_api_key", "gemini_api_key"):
        val = os.getenv(name, "").strip()
        if val and not val.startswith("your_"):
            return val
    return ""


def gemini_generate_text(
    *,
    system_prompt: str,
    user_text: str,
    image_jpeg: bytes | None = None,
    temperature: float = 0.1,
    max_output_tokens: int = 1200,
    timeout: float = 25.0,
) -> str | None:
    """Call Gemini generateContent and return raw text, or None if no key is configured."""
    key = gemini_api_key()
    if not key:
        return None

    model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    parts: list[dict] = []
    if image_jpeg is not None:
        parts.append({
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": base64.b64encode(image_jpeg).decode("ascii"),
            }
        })
    parts.append({"text": user_text})

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
            "responseMimeType": "application/json",
        },
    }
    r = httpx.post(url, params={"key": key}, json=payload, timeout=timeout)
    r.raise_for_status()
    candidates = r.json().get("candidates") or []
    if not candidates:
        raise ValueError("empty_candidates")
    out_parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in out_parts if isinstance(p, dict))
    if not text.strip():
        raise ValueError("empty_text")
    return text
