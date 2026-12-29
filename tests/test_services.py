import datetime

from english_cli import services
from english_cli.storage import Database


def test_lookup_uses_saved_definition_without_network(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    database.save_word("amber", [{"pos": "n", "definition": "A golden color"}])

    def unexpected_network_call(url):
        raise AssertionError(f"Network call was not expected: {url}")

    monkeypatch.setattr(services, "_fetch_json", unexpected_network_call)

    assert services.lookup_word(" Amber ", database=database) == {
        "word": "amber",
        "definitions": [{"pos": "n", "definition": "A golden color"}],
    }


def test_lookup_fetches_and_persists_missing_definition(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    requested = []

    def fake_fetch(url):
        requested.append(url)
        return [{"word": "serendipity", "defs": ["n\tA fortunate discovery"]}]

    monkeypatch.setattr(services, "_fetch_json", fake_fetch)

    entry = services.lookup_word("Serendipity", database=database)

    assert requested
    assert entry["definitions"] == [
        {"pos": "n", "definition": "A fortunate discovery"}
    ]
    assert database.get_word("serendipity") == entry


def test_extract_candidates_and_triage_use_local_store(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    document = tmp_path / "reading.md"
    document.write_text("amber amber", encoding="utf-8")
    database.mark_known({"cedar"})
    def save_word(word, include_examples=False, database=None):
        definitions = [{"pos": "n", "definition": f"Definition of {word}"}]
        database.save_word(word, definitions)
        return {"word": word, "definitions": definitions}

    monkeypatch.setattr(services, "lookup_word", save_word)
    monkeypatch.setattr(services, "ask_llm", lambda *args, **kwargs: "- **amber**: a color")

    result = services.extract_candidates(str(document), database=database)
    assert result["candidates"] == [{"word": "amber", "count": 2}]

    triage = services.complete_triage(
        result["document_id"],
        ["amber"],
        generate_glossary=True,
        database=database,
    )
    assert triage["added_words"] == ["amber"]
    assert triage["glossary"] == "- **amber**: a color"
    assert database.get_word("amber") is not None


def test_review_service_preserves_sm2_and_due_dates(tmp_path):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    database.save_word("resilient", [{"definition": "Able to recover quickly"}])

    result = services.submit_review(
        "resilient",
        3,
        database=database,
        today=datetime.date(2026, 12, 28),
    )

    assert result == {
        "repetitions": 1,
        "ease_factor": 2.5,
        "interval": 3,
        "due_date": "2026-12-31",
        "last_reviewed": "2026-12-28",
    }
    assert database.due_words(today="2026-12-30") == []


def test_recall_feedback_is_optional_and_does_not_change_schedule(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    database.save_word("amber", [{"definition": "A golden-brown color"}])
    monkeypatch.setattr(services, "ask_llm", lambda *args, **kwargs: "Close: it is a color.")

    feedback = services.evaluate_recall("amber", "a shade of yellow", database)

    assert feedback == "Close: it is a color."
    assert database.get_srs_state("amber") is None
