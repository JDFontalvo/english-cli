import sys
import types

import pytest

from english_cli import ai_config
from english_cli.storage import Database


def valid_settings(**changes):
    settings = {
        "provider": "freellmapi",
        "endpoint": "https://api.example.test/v1/chat/completions",
        "model": "fast-model",
    }
    settings.update(changes)
    return settings


def install_fake_keyring(monkeypatch, initial_key=None):
    backend = types.SimpleNamespace(priority=1)
    state = {"key": initial_key}
    keyring = types.ModuleType("keyring")
    keyring.get_keyring = lambda: backend
    keyring.get_password = lambda service, username: state["key"]

    def set_password(service, username, value):
        state["key"] = value

    def delete_password(service, username):
        if state["key"] is None:
            raise RuntimeError("No saved key")
        state["key"] = None

    keyring.set_password = set_password
    keyring.delete_password = delete_password
    monkeypatch.setitem(sys.modules, "keyring", keyring)
    monkeypatch.setattr(ai_config, "load_dotenv", lambda: None)
    return state


def test_validate_ai_settings_requires_safe_endpoint_and_valid_text():
    assert ai_config.validate_ai_settings(valid_settings()) == valid_settings()
    assert ai_config.validate_ai_settings(
        valid_settings(endpoint="http://localhost:3001/v1/chat/completions")
    )["endpoint"] == "http://localhost:3001/v1/chat/completions"

    for settings in (
        valid_settings(endpoint="http://api.example.test/chat"),
        valid_settings(endpoint="file:///tmp/request"),
        valid_settings(model="two words"),
        valid_settings(endpoint=None),
        valid_settings(provider=[]),
    ):
        with pytest.raises(ValueError):
            ai_config.validate_ai_settings(settings)


def test_ai_settings_are_saved_with_environment_overrides_reported(tmp_path, monkeypatch):
    install_fake_keyring(monkeypatch)
    monkeypatch.delenv("FLA_KEY", raising=False)
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    database.save_ai_settings(
        "freellmapi",
        "https://saved.example.test/v1/chat/completions",
        "saved-model",
    )
    monkeypatch.setenv("FLA_URL", "https://env.example.test/v1/chat/completions")
    monkeypatch.setenv("FLA_MODEL", "environment-model")

    settings = ai_config.effective_ai_settings(database)

    assert settings["endpoint"] == "https://env.example.test/v1/chat/completions"
    assert settings["saved_endpoint"] == "https://saved.example.test/v1/chat/completions"
    assert settings["endpoint_source"] == "environment"
    assert settings["model"] == "environment-model"
    assert settings["saved_model"] == "saved-model"
    assert settings["model_source"] == "environment"
    assert settings["providers"] == list(ai_config.PROVIDERS)


def test_api_key_is_saved_only_in_the_system_keyring(monkeypatch):
    keyring_state = install_fake_keyring(monkeypatch)
    monkeypatch.delenv("FLA_KEY", raising=False)

    ai_config.save_api_key("  secret-value  ")

    assert keyring_state["key"] == "secret-value"
    assert ai_config.api_key_status() == {
        "configured": True,
        "source": "system keyring",
        "secure_storage_available": True,
    }

    ai_config.clear_api_key()
    assert keyring_state["key"] is None


def test_environment_api_key_takes_precedence_over_keyring(monkeypatch):
    install_fake_keyring(monkeypatch, initial_key="saved-key")
    monkeypatch.setenv("FLA_KEY", "environment-key")

    with pytest.raises(RuntimeError, match="takes precedence"):
        ai_config.save_api_key("new-key")

    assert ai_config.api_key_status()["source"] == "environment"
