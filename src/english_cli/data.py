from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def merge_known_words(*paths: str | Path) -> set[str]:
    merged: set[str] = set()
    for path in paths:
        file_path = Path(path)
        if not file_path.is_file():
            continue
        merged.update(
            line.strip().lower()
            for line in file_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    return merged


def write_known_words(path: str | Path, words: set[str] | list[str]) -> None:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    normalized = sorted({word.strip().lower() for word in words if word.strip()})
    file_path.write_text("".join(f"{word}\n" for word in normalized), encoding="utf-8")


def merge_json_objects(*paths: str | Path) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for path in paths:
        file_path = Path(path)
        if not file_path.is_file():
            continue
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = merge_mapping(merged[key], value)
            else:
                merged[key] = value
    return merged


def merge_mapping(primary: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = dict(primary)
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_mapping(merged[key], value)
        else:
            merged[key] = value
    return merged
