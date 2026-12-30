import json
import sqlite3

import pytest

from english_cli.storage import Database


def test_legacy_data_is_imported_without_removing_source_files(tmp_path):
    legacy = tmp_path / "cache"
    glossaries = legacy / "glossaries"
    glossaries.mkdir(parents=True)
    dictionary_file = legacy / "dict_cache.json"
    srs_file = legacy / "srs_cache.json"
    known_file = legacy / "known_words.txt"
    glossary_file = glossaries / "chapter.md"
    dictionary_contents = json.dumps(
        {
            "Amber": {
                "definitions": [{"pos": "n", "definition": "A golden color"}],
                "examples": "An amber light.",
            }
        }
    )
    dictionary_file.write_text(dictionary_contents, encoding="utf-8")
    srs_file.write_text(
        json.dumps(
            {
                "amber": {
                    "reps": 2,
                    "ease": 2.4,
                    "interval": 6,
                    "next_review": "2026-12-30",
                }
            }
        ),
        encoding="utf-8",
    )
    known_file.write_text("Resilient\n", encoding="utf-8")
    glossary_file.write_text("# Chapter glossary\n", encoding="utf-8")

    database = Database(tmp_path / "english.sqlite3", legacy, glossaries)

    assert database.get_word("AMBER") == {
        "word": "amber",
        "definitions": [{"pos": "n", "definition": "A golden color"}],
        "examples": "An amber light.",
    }
    assert database.get_srs_state("amber") == {
        "repetitions": 2,
        "ease_factor": 2.4,
        "interval": 6,
        "due_date": "2026-12-30",
        "last_reviewed": None,
    }
    assert database.known_words() == {"resilient"}
    assert dictionary_file.is_file()
    assert dictionary_file.read_text(encoding="utf-8") == dictionary_contents
    assert srs_file.is_file()
    assert known_file.is_file()
    assert glossary_file.is_file()

    dictionary_file.write_text("{}", encoding="utf-8")
    Database(tmp_path / "english.sqlite3", legacy, glossaries)
    assert database.get_word("amber") is not None


def test_import_failure_is_explicit_and_can_be_retried(tmp_path):
    legacy = tmp_path / "cache"
    legacy.mkdir()
    (legacy / "dict_cache.json").write_text("{broken", encoding="utf-8")
    database_path = tmp_path / "english.sqlite3"

    with pytest.raises(ValueError, match="invalid JSON"):
        Database(database_path, legacy, tmp_path / "missing-glossaries")

    (legacy / "dict_cache.json").write_text(
        json.dumps({"cedar": {"definitions": [{"definition": "A tree"}]}}),
        encoding="utf-8",
    )
    database = Database(database_path, legacy, tmp_path / "missing-glossaries")
    assert database.get_word("cedar")["definitions"][0]["definition"] == "A tree"


def test_review_updates_srs_and_stats_transactionally(tmp_path):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    database.save_word("Amber", [{"pos": "n", "definition": "A color"}])
    assert database.due_words(today="2026-01-10") == ["amber"]

    database.record_review(
        "amber",
        3,
        {
            "repetitions": 1,
            "ease_factor": 2.5,
            "interval": 3,
            "due_date": "2026-01-13",
            "last_reviewed": "2026-01-10",
        },
    )

    assert database.due_words(today="2026-01-10") == []
    assert database.get_stats(today="2026-01-10") == {
        "total_words": 1,
        "reviewed": 1,
        "due_today": 0,
        "learning": 1,
        "mastered": 0,
        "upcoming": {"2026-01-13": 1},
    }
    with pytest.raises(ValueError, match="between 1 and 4"):
        database.record_review("amber", 5, {})


def test_database_refuses_a_newer_unknown_schema(tmp_path):
    database_path = tmp_path / "english.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA user_version = 99")

    with pytest.raises(RuntimeError, match="newer than supported"):
        Database(database_path, tmp_path / "no-cache")


def test_again_rating_is_due_on_its_scheduled_day(tmp_path):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    database.save_word("cedar", [{"definition": "A tree"}])
    database.record_review(
        "cedar",
        1,
        {
            "repetitions": 0,
            "ease_factor": 2.3,
            "interval": 1,
            "due_date": "2026-01-11",
            "last_reviewed": "2026-01-10",
        },
    )

    assert database.get_stats(today="2026-01-10")["due_today"] == 0
    assert database.get_stats(today="2026-01-10")["learning"] == 1
    assert database.due_words(today="2026-01-10") == []
    assert database.due_words(today="2026-01-11") == ["cedar"]


def test_word_contexts_are_stored_and_returned_with_the_word(tmp_path):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")

    context = database.save_context(
        "arduous",
        "#a91f4c",
        "Mentally exhausting",
        "It was an arduous workweek.",
        "After an arduous week",
        "/tmp/book.txt",
        "Page 2",
    )

    assert context["source"]["context_hash"] == "#a91f4c"
    entry = database.get_word("arduous")
    assert entry["contexts"]["#a91f4c"]["definition"] == "Mentally exhausting"
