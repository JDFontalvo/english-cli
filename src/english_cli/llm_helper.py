from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from .paths import load_dotenv

load_dotenv()


def router_url() -> str:
    return (
        os.environ.get("FLA_URL")
        or os.environ.get("ENGLISH_CLI_ROUTER_URL")
        or "http://localhost:3001/v1/chat/completions"
    )


def ask_llm(
    prompt: str,
    system: str = "You are a concise English tutor.",
    model: str = "auto:fast",
    timeout: int = 15,
    max_tokens: int = 250,
) -> str | None:
    load_dotenv()
    api_key = os.environ.get("FLA_KEY", "")
    if not api_key:
        return None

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
        router_url(),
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
