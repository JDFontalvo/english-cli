from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from .ai_config import api_key_for_request
from .paths import load_dotenv

load_dotenv()


def _saved_ai_settings() -> dict[str, str]:
    from .storage import default_database

    return default_database().get_ai_settings()


def router_url(configured_endpoint: str | None = None) -> str:
    load_dotenv()
    return (
        os.environ.get("FLA_URL")
        or os.environ.get("ENGLISH_CLI_ROUTER_URL")
        or configured_endpoint
        or _saved_ai_settings()["endpoint"]
    )


def ask_llm(
    prompt: str,
    system: str = "You are a concise English tutor.",
    model: str | None = None,
    timeout: int = 15,
    max_tokens: int = 250,
    endpoint: str | None = None,
) -> str | None:
    load_dotenv()
    api_key = api_key_for_request()
    if not api_key:
        return None
    model = model or os.environ.get("FLA_MODEL") or _saved_ai_settings()["model"]

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.3,
        "max_tokens": max_tokens,
    }
    request = urllib.request.Request(
        router_url(endpoint),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "english-cli/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
    except (
        urllib.error.URLError,
        KeyError,
        IndexError,
        TimeoutError,
        TypeError,
        json.JSONDecodeError,
    ):
        return None
