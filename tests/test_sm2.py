from english_cli.sm2 import due_date, update_sm2
import datetime


def test_again_resets_repetitions_and_interval():
    assert update_sm2(1, 4, 12, 2.5) == (0, 1, 2.3)


def test_good_progresses_from_zero_then_one():
    assert update_sm2(3, 0, 0, 2.5) == (1, 3, 2.5)
    assert update_sm2(3, 1, 3, 2.5) == (2, 6, 2.5)


def test_due_date():
    today = datetime.date(2026, 1, 10)
    assert due_date(7, today) == "2026-01-17"
