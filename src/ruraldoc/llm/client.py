"""OpenAI-compatible LLM client for RuralDoc.

Supports multiple providers behind one interface (OpenAI + any OpenAI-compatible
endpoint such as SiliconFlow), so the baseline comparison can call GPT-5, Qwen,
DeepSeek, etc. without touching the reasoning code. The rest of the pipeline
just calls ``call_llm`` / ``call_llm_json``.
"""

from __future__ import annotations

import json
import os

try:
    from dotenv import load_dotenv
except ImportError:  # API-free mode does not require python-dotenv
    def load_dotenv() -> bool:
        return False


load_dotenv()

DEFAULT_MODEL = os.environ.get("OPENAI_MODEL", "gpt-5-nano")

# Each provider is an OpenAI-compatible endpoint. base_url=None means the
# official OpenAI API. Keys are read from the named environment variable.
PROVIDERS = {
    "openai": {"base_url": os.environ.get("OPENAI_BASE_URL"), "key_env": "OPENAI_API_KEY"},
    "siliconflow": {
        "base_url": os.environ.get("SILICONFLOW_BASE_URL", "https://api.siliconflow.com/v1"),
        "key_env": "SILICONFLOW_API_KEY",
    },
}


class LLMError(RuntimeError):
    """Raised when the LLM cannot be called or returns unusable output."""


def llm_available(provider: str = "openai") -> bool:
    """Return True if the provider's API key is configured (not validated)."""
    cfg = PROVIDERS.get(provider, PROVIDERS["openai"])
    return bool(os.environ.get(cfg["key_env"]))


def _client(provider: str = "openai"):
    cfg = PROVIDERS.get(provider)
    if cfg is None:
        raise LLMError(f"Unknown provider '{provider}'. Known: {list(PROVIDERS)}")
    api_key = os.environ.get(cfg["key_env"])
    if not api_key:
        raise LLMError(
            f"{cfg['key_env']} is not set. Add it to your .env file before calling "
            f"the '{provider}' provider."
        )
    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise LLMError("openai package not installed. Run: pip install openai") from exc
    return OpenAI(api_key=api_key, base_url=cfg["base_url"], timeout=60, max_retries=2)


def call_llm(
    prompt: str,
    *,
    model: str | None = None,
    json_mode: bool = False,
    provider: str = "openai",
) -> str:
    """Send a prompt to the LLM and return the raw text response."""
    client = _client(provider)
    kwargs: dict = {
        "model": model or DEFAULT_MODEL,
        "messages": [{"role": "user", "content": prompt}],
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    temperature = os.environ.get("OPENAI_TEMPERATURE")
    if temperature is not None:
        kwargs["temperature"] = float(temperature)

    try:
        response = client.chat.completions.create(**kwargs)
    except Exception as exc:  # noqa: BLE001 - surface any SDK/API error uniformly
        raise LLMError(f"LLM call failed: {exc}") from exc

    return (response.choices[0].message.content or "").strip()


def call_llm_json(
    prompt: str, *, model: str | None = None, provider: str = "openai"
) -> dict:
    """Send a prompt in JSON mode and parse the response into a dict.

    Some open models ignore JSON mode or wrap output in ```json fences, so we
    strip fences and extract the outermost JSON object before parsing.
    """
    raw = call_llm(prompt, model=model, json_mode=True, provider=provider)
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.lstrip().lower().startswith("json"):
            text = text.lstrip()[4:]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1:
        text = text[start : end + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"LLM did not return valid JSON: {raw[:200]}") from exc
