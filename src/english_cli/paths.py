from __future__ import annotations

import os
from pathlib import Path


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE pairs from a local .env without overriding the environment."""
    candidates = [
        path,
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        candidate = candidate.expanduser()
        if not candidate.is_file():
            continue
        for raw_line in candidate.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("\"").strip("'")
            os.environ.setdefault(key, value)
        return


def english_cli_home() -> Path:
    override = os.environ.get("ENGLISH_CLI_DATA_DIR") or os.environ.get("ENGLISH_CLI_HOME")
    if override:
        return Path(override).expanduser().resolve()
    xdg_data_home = os.environ.get("XDG_DATA_HOME")
    if xdg_data_home:
        return Path(xdg_data_home).expanduser() / "english-cli"
    return Path.home() / ".local" / "share" / "english-cli"


def cache_dir() -> Path:
    override = os.environ.get("XDG_CACHE_HOME")
    base = Path(override).expanduser() if override else Path.home() / ".cache"
    return base / "dict"


def dict_cache_file() -> Path:
    return cache_dir() / "dict_cache.json"


def srs_cache_file() -> Path:
    return cache_dir() / "srs_cache.json"


def known_words_file() -> Path:
    return cache_dir() / "known_words.txt"


def glossary_dir() -> Path:
    return cache_dir() / "glossaries"
