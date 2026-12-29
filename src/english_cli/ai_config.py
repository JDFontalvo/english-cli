from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit

from .paths import load_dotenv
from .storage import Database

PROVIDERS = ({"id": "freellmapi", "label": "FreeLLMAPI (OpenAI-compatible)"},)
KEYRING_SERVICE = "english-cli"
KEYRING_USERNAME = "FLA_KEY"
DEFAULT_ENDPOINT = "http://localhost:3001/v1/chat/completions"
DEFAULT_MODEL = "auto:fast"


def validate_ai_settings(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise ValueError("AI settings must be an object")
    provider = payload.get("provider", "freellmapi")
    if not isinstance(provider, str):
        raise ValueError("Choose a supported AI provider")
    if provider not in {item["id"] for item in PROVIDERS}:
        raise ValueError("This AI provider is not supported yet")

    endpoint = payload.get("endpoint", "")
    model = payload.get("model", "")
    if not isinstance(endpoint, str) or not isinstance(model, str):
        raise ValueError("Endpoint and model must be text")
    endpoint = endpoint.strip()
    try:
        parsed = urlsplit(endpoint)
        hostname = parsed.hostname
        parsed.port
    except ValueError as exc:
        raise ValueError("Enter a valid API endpoint URL") from exc
    if (
        parsed.scheme not in {"https", "http"}
        or not hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise ValueError("Enter a valid HTTPS API endpoint URL")
    if parsed.scheme == "http" and hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise ValueError("Use HTTPS for remote API endpoints")

    model = model.strip()
    if not model or len(model) > 128 or any(char.isspace() for char in model):
        raise ValueError("Model name must be 1-128 characters without spaces")
    return {"provider": provider, "endpoint": endpoint, "model": model}


def effective_ai_settings(database: Database) -> dict[str, Any]:
    load_dotenv()
    saved = database.get_ai_settings()
    env_endpoint = os.environ.get("FLA_URL") or os.environ.get(
        "ENGLISH_CLI_ROUTER_URL"
    )
    env_model = os.environ.get("FLA_MODEL")
    return {
        **saved,
        "endpoint": env_endpoint or saved["endpoint"],
        "model": env_model or saved["model"],
        "saved_endpoint": saved["endpoint"],
        "saved_model": saved["model"],
        "endpoint_source": "environment" if env_endpoint else "application",
        "model_source": "environment" if env_model else "application",
        "providers": list(PROVIDERS),
        "api_key": api_key_status(),
    }


def _keyring() -> Any:
    try:
        import keyring
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Secure key storage is unavailable. Reinstall with the desktop extra."
        ) from exc
    try:
        backend = keyring.get_keyring()
        if backend.priority <= 0:
            raise RuntimeError(
                "No system keyring is available. Enable the desktop's secure key store "
                "before saving an API key."
            )
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Could not access the system keyring: {exc}") from exc
    return keyring


def api_key_status() -> dict[str, Any]:
    load_dotenv()
    if os.environ.get("FLA_KEY"):
        return {
            "configured": True,
            "source": "environment",
            "secure_storage_available": True,
        }
    try:
        keyring = _keyring()
        value = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
    except Exception as exc:
        return {
            "configured": False,
            "source": "unavailable",
            "secure_storage_available": False,
            "error": str(exc),
        }
    return {
        "configured": bool(value),
        "source": "system keyring" if value else "none",
        "secure_storage_available": True,
    }


def api_key_for_request() -> str | None:
    load_dotenv()
    environment_key = os.environ.get("FLA_KEY")
    if environment_key:
        return environment_key
    try:
        keyring = _keyring()
        return keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
    except Exception:
        return None


def save_api_key(value: str) -> None:
    key = value.strip()
    if not key:
        raise ValueError("API key cannot be empty")
    load_dotenv()
    if os.environ.get("FLA_KEY"):
        raise RuntimeError(
            "FLA_KEY is set in the environment or .env and takes precedence over "
            "the key stored in the system keyring."
        )
    keyring = _keyring()
    try:
        keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, key)
    except Exception as exc:
        raise RuntimeError(f"Could not save the API key to the system keyring: {exc}") from exc


def clear_api_key() -> None:
    load_dotenv()
    if os.environ.get("FLA_KEY"):
        raise RuntimeError(
            "FLA_KEY is set in the environment or .env; remove it there first."
        )
    keyring = _keyring()
    try:
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USERNAME)
    except Exception as exc:
        raise RuntimeError(f"Could not remove the API key from the system keyring: {exc}") from exc
