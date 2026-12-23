from __future__ import annotations

import datetime


def update_sm2(
    choice: int,
    repetitions: int = 0,
    interval: int = 0,
    ease_factor: float = 2.5,
) -> tuple[int, int, float]:
    """Return (repetitions, interval, ease_factor) using SM-2 behavior."""
    if choice == 1:
        repetitions = 0
        interval = 1
        ease_factor = max(1.3, ease_factor - 0.2)
    elif choice == 2:
        interval = 1 if repetitions == 0 else max(1, int(interval * 1.2))
        ease_factor = max(1.3, ease_factor - 0.15)
        repetitions += 1
    elif choice == 3:
        interval = 3 if repetitions == 0 else 6 if repetitions == 1 else int(interval * ease_factor)
        repetitions += 1
    elif choice == 4:
        if repetitions == 0:
            interval = 7
        elif repetitions == 1:
            interval = 10
        else:
            interval = int(interval * ease_factor * 1.3)
        ease_factor += 0.15
        repetitions += 1
    else:
        raise ValueError("choice must be 1, 2, 3, or 4")
    return repetitions, interval, ease_factor


def due_date(interval: int, today: datetime.date | None = None) -> str:
    today = today or datetime.date.today()
    return (today + datetime.timedelta(days=interval)).isoformat()


def normalize_card(card: dict) -> dict:
    """Add canonical field names while preserving legacy cache keys."""
    normalized = dict(card)
    normalized.setdefault("repetitions", card.get("reps", 0))
    normalized.setdefault("ease_factor", card.get("ease", 2.5))
    normalized.setdefault("interval", card.get("interval", 0))
    normalized.setdefault("due_date", card.get("next_review"))
    return normalized
