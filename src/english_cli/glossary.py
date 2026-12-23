from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TypeVar


T = TypeVar("T")


def chunk_items(items: Sequence[T] | Iterable[T], size: int = 30) -> list[list[T]]:
    if size < 1:
        raise ValueError("size must be at least 1")
    values = list(items)
    return [values[index:index + size] for index in range(0, len(values), size)]
