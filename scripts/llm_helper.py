#!/usr/bin/env python3
import os
import json
import urllib.request
import urllib.error
from pathlib import Path

# Load a repository-local .env without overriding already-configured variables.
def _load_dotenv():
    for candidate in (Path.cwd() / ".env", Path(__file__).resolve().parents[1] / ".env"):
        if not candidate.is_file():
            continue
        for raw_line in candidate.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"").strip("'"))
        return

_load_dotenv()

ROUTER_URL = (
    os.environ.get("FLA_URL")
    or os.environ.get("ENGLISH_CLI_ROUTER_URL")
    or "http://localhost:3001/v1/chat/completions"
)
API_KEY = os.environ.get("FLA_KEY", "")

def ask_llm(prompt, system="You are a concise English tutor.", model="auto:fast", timeout=15, max_tokens=250):
    """Send a short prompt to FreeLLMAPI. Returns text or None if unavailable."""
    if not API_KEY:
        return None

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.3,
        "max_tokens": max_tokens
    }

    req = urllib.request.Request(
        ROUTER_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
            "User-Agent": "dict-cli/1.0"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
    except (urllib.error.URLError, KeyError, IndexError, TimeoutError):
        return None
