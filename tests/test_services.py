import datetime

from english_cli import reading, services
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


def test_context_lookup_and_review_queue(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    monkeypatch.setattr(
        services,
        "ask_llm",
        lambda *args, **kwargs: "Definition: A difficult task.\nExample: The climb was arduous.",
    )

    context = services.lookup_context(
        "arduous",
        "It was an arduous climb.",
        "/tmp/book.txt",
        "Paragraph 1",
        database,
    )

    assert context["word"] == "arduous"
    assert context["definition"] == "A difficult task."
    assert context["source"]["context_hash"].startswith("#")
    assert database.get_word("arduous")["contexts"]

    queued = services.queue_review_word("arduous", database)
    assert queued == {"word": "arduous", "queued": True}
    assert database.get_srs_state("arduous")["interval"] == 0

    denied = services.deny_review_word("arduous", database)
    assert denied == {"word": "arduous", "removed": True}
    assert database.get_srs_state("arduous") is None


def test_context_lookup_uses_wordnet_candidate_meanings(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    prompts = []

    def fake_llm(prompt, **kwargs):
        prompts.append(prompt)
        return "Definition: A financial institution.\nExample: She went to the bank."

    monkeypatch.setattr(services, "ask_llm", fake_llm)
    services.lookup_context(
        "bank",
        "She went to the bank to deposit her paycheck.",
        "/tmp/book.pdf",
        "Page 1, paragraph 1",
        database,
        baseline_meanings=["A financial institution that accepts deposits."],
    )

    assert "A financial institution that accepts deposits." in prompts[0]
    assert "Use the reference meanings as candidate senses" in prompts[0]


def test_interactive_export_is_structured_by_paragraph(tmp_path):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    database.save_word("amber", [{"definition": "A golden-brown color"}])

    export = services.export_interactive_markdown(
        "/tmp/quiet.md",
        "quiet.md",
        [{"number": 1, "text": "Amber light filled the room."}],
        ["A1", "A2", "B1", "B2", "C1", "C1+"],
        database,
    )

    assert "## Paragraph 1" in export["markdown"]
    assert "### Basic Meanings (Paragraph 1)" in export["markdown"]
    assert "<span style=\"background:" in export["markdown"]
    assert "**amber** `B1`" in export["markdown"]


def test_interactive_reader_starts_with_one_pdf_page(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    document = tmp_path / "reading.pdf"
    document.write_bytes(b"pdf placeholder")
    monkeypatch.setattr(reading, "pdf_page_count", lambda path: 12)
    monkeypatch.setattr(
        reading,
        "extract_pdf_pages",
        lambda path, start, end: ["An amber light filled the room."],
    )

    result = services.load_interactive_document(str(document), database=database)

    assert result["chunk"]["start_page"] == 1
    assert result["chunk"]["end_page"] == 1
    assert result["chunk"]["has_next"] is True
    assert result["paragraphs"][0]["page_number"] == 1
    assert result["highlighted"]["amber"]["basic_definitions"]


def test_interactive_chunk_caps_actual_text_weight_and_page_range(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    document = tmp_path / "reading.pdf"
    document.write_bytes(b"pdf placeholder")
    monkeypatch.setattr(reading, "pdf_page_count", lambda path: 20)
    monkeypatch.setattr(
        reading,
        "extract_pdf_pages",
        lambda path, start, end: ["amber" + " the" * 4200 for _ in range(end - start + 1)],
    )

    result = services.load_interactive_chunk(
        str(document),
        range_start=2,
        range_end=20,
        start_page=2,
        page_bytes_hint=16 * 1024,
        database=database,
    )

    assert result["chunk"]["start_page"] == 2
    assert result["chunk"]["end_page"] == 4
    assert result["chunk"]["text_bytes"] <= 64 * 1024
    assert result["chunk"]["has_next"] is True


def test_document_export_keeps_all_selected_pdf_pages(tmp_path, monkeypatch):
    database = Database(tmp_path / "english.sqlite3", tmp_path / "no-cache")
    document = tmp_path / "reading.pdf"
    document.write_bytes(b"pdf placeholder")
    monkeypatch.setattr(reading, "pdf_page_count", lambda path: 3)
    monkeypatch.setattr(
        reading,
        "extract_pdf_pages",
        lambda path, start, end: [
            "Amber light.",
            "Resilient branches.",
            "Solitude helps.",
        ],
    )

    result = services.export_document_markdown(
        str(document),
        page_from=1,
        page_to=3,
        bands=["A1", "A2", "B1", "B2", "C1", "C1+"],
        database=database,
    )

    assert "## Page 1 · Paragraph 1" in result["markdown"]
    assert "## Page 3 · Paragraph 3" in result["markdown"]
