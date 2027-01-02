from __future__ import annotations

import datetime
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .ai_config import api_key_status
from .filtering import find_candidates
from .glossary import chunk_items
from .llm_helper import ask_llm
from .paths import glossary_dir
from .pdf_adapter import extract_text
from .sm2 import due_date, update_sm2
from .storage import Database, default_database
from .reading import (
    build_interactive_chunk,
    build_interactive_document,
    context_hash,
    export_markdown,
    load_document_paragraphs,
)


def _parse_definitions(raw_definitions: list[str]) -> list[dict[str, str]]:
    definitions = []
    for item in raw_definitions[:5]:
        parts = item.split("\t", 1)
        definitions.append(
            {
                "pos": parts[0].strip() if len(parts) > 1 else "",
                "definition": parts[1] if len(parts) > 1 else parts[0],
            }
        )
    return definitions


def _fetch_json(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "english-cli/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"Dictionary service is unavailable: {exc}") from exc


def lookup_word(
    word: str,
    include_examples: bool = False,
    database: Database | None = None,
) -> dict[str, Any]:
    normalized = word.strip().lower()
    if not normalized:
        raise ValueError("Enter a word to look up")
    store = database or default_database()
    entry = store.get_word(normalized)
    if entry is None or not entry["definitions"]:
        encoded = urllib.parse.quote(normalized)
        data = _fetch_json(
            f"https://api.datamuse.com/words?sp={encoded}&md=d&max=1"
        )
        if (
            not data
            or not isinstance(data, list)
            or not isinstance(data[0], dict)
            or not data[0].get("defs")
        ):
            data = _fetch_json(
                f"https://api.datamuse.com/words?ml={encoded}&md=d&max=1"
            )
        if (
            not data
            or not isinstance(data, list)
            or not isinstance(data[0], dict)
            or not data[0].get("defs")
        ):
            raise LookupError(f"No definition found for {normalized!r}")
        definitions = _parse_definitions(data[0]["defs"])
        store.save_word(normalized, definitions)
        entry = store.get_word(normalized)

    if entry is None:
        raise RuntimeError(f"Definition for {normalized!r} could not be saved")
    if include_examples and not entry.get("examples"):
        prompt = (
            f"Word: '{normalized}'. Give 2 natural, concise everyday English "
            "example sentences. Do not translate. Return one sentence per line."
        )
        examples = ask_llm(
            prompt,
            system="You are a concise English-only language tutor.",
            timeout=30,
            max_tokens=250,
        )
        if examples:
            store.save_word(normalized, entry["definitions"], examples)
            entry["examples"] = examples
    return entry


def extract_candidates(
    file_path: str,
    page_from: int | None = None,
    page_to: int | None = None,
    limit: int | None = None,
    database: Database | None = None,
) -> dict[str, Any]:
    path = Path(file_path).expanduser()
    if path.suffix.lower() not in {".pdf", ".txt", ".md"}:
        raise ValueError("Choose a PDF, TXT, or Markdown file")
    if page_from is not None and page_from < 1:
        raise ValueError("Starting page must be at least 1")
    if page_to is not None and page_to < 1:
        raise ValueError("Ending page must be at least 1")
    if page_from is not None and page_to is not None and page_to < page_from:
        raise ValueError("Ending page must not be before the starting page")
    if limit is not None and limit < 1:
        raise ValueError("Word limit must be at least 1")
    text = extract_text(path, page_from, page_to)
    if not text.strip():
        raise ValueError("No readable text was found in the selected document or range")
    store = database or default_database()
    candidates = find_candidates(
        text,
        dict_words=store.word_keys(),
        known_words=store.known_words(),
        limit=limit,
    )
    label = path.name
    if page_from is not None or page_to is not None:
        label += f" (pages {page_from or 1}-{page_to or 'end'})"
    document_id = store.add_document(
        str(path),
        label,
        candidates,
        page_from=page_from,
        page_to=page_to,
    )
    return {
        "document_id": document_id,
        "source_path": str(path.resolve()),
        "label": label,
        "candidates": [
            {"word": candidate, "count": count} for candidate, count in candidates
        ],
    }


def complete_triage(
    document_id: int,
    selected_words: list[str],
    mark_remaining_known: bool = False,
    generate_glossary: bool = True,
    save_glossary_file: bool = False,
    database: Database | None = None,
) -> dict[str, Any]:
    store = database or default_database()
    document = store.get_document(document_id)
    if document is None:
        raise KeyError(f"Unknown document id: {document_id}")
    candidate_words = {item["word"] for item in document["candidates"]}
    selected = {word.strip().lower() for word in selected_words if word.strip()}
    if not selected.issubset(candidate_words):
        raise ValueError("Selection contains words that are not candidates in this document")
    store.select_document_words(document_id, selected)
    remaining = candidate_words - selected
    if mark_remaining_known:
        store.mark_known(remaining)

    ordered_selected = [
        item["word"] for item in document["candidates"] if item["word"] in selected
    ]
    glossary = None
    if ordered_selected and generate_glossary:
        pieces = []
        for chunk in chunk_items(ordered_selected, 30):
            prompt = (
                f"I am about to read '{document['label']}'. Create a concise "
                f"English-only pre-reading glossary for: {', '.join(chunk)}. "
                "Use exactly '- **word**: brief English definition' per line. "
                "Do not include translations."
            )
            response = ask_llm(
                prompt,
                system="You are a concise English-only reading coach.",
                timeout=40,
                max_tokens=1200,
            )
            if response:
                pieces.append(response)
        if pieces:
            glossary = "\n".join(pieces)
            store.save_glossary(glossary, document_id=document_id)
            if save_glossary_file:
                directory = glossary_dir()
                directory.mkdir(parents=True, exist_ok=True)
                filename = re.sub(r"[^a-zA-Z0-9_-]", "_", document["label"]) + ".md"
                output_path = directory / filename
                output_path.write_text(
                    f"# Glossary: {document['label']}\n\n{glossary}\n",
                    encoding="utf-8",
                )

    added: list[str] = []
    failures: list[dict[str, str]] = []
    for word in ordered_selected:
        try:
            lookup_word(word, include_examples=True, database=store)
            added.append(word)
        except (RuntimeError, LookupError) as exc:
            failures.append({"word": word, "error": str(exc)})
    return {
        "added_words": added,
        "known_words": sorted(remaining) if mark_remaining_known else [],
        "glossary": glossary,
        "failures": failures,
    }


def due_cards(database: Database | None = None) -> list[dict[str, Any]]:
    store = database or default_database()
    cards = []
    for word in store.due_words():
        entry = store.get_word(word)
        if entry is not None:
            cards.append(entry)
    return cards


def submit_review(
    word: str,
    rating: int,
    database: Database | None = None,
    today: datetime.date | None = None,
) -> dict[str, Any]:
    if rating not in (1, 2, 3, 4):
        raise ValueError("Rating must be 1, 2, 3, or 4")
    store = database or default_database()
    if store.get_word(word) is None:
        raise KeyError(f"Word is not in the dictionary: {word}")
    previous = store.get_srs_state(word) or {
        "repetitions": 0,
        "ease_factor": 2.5,
        "interval": 0,
    }
    repetitions, interval, ease_factor = update_sm2(
        rating,
        int(previous["repetitions"]),
        int(previous["interval"]),
        float(previous["ease_factor"]),
    )
    reviewed_on = today or datetime.date.today()
    state = {
        "repetitions": repetitions,
        "ease_factor": ease_factor,
        "interval": interval,
        "due_date": due_date(interval, reviewed_on),
        "last_reviewed": reviewed_on.isoformat(),
    }
    store.record_review(word, rating, state)
    return state


def evaluate_recall(
    word: str,
    guess: str,
    database: Database | None = None,
) -> str | None:
    normalized = word.strip().lower()
    answer = guess.strip()
    if not answer:
        return None
    entry = (database or default_database()).get_word(normalized)
    if entry is None:
        raise KeyError(f"Word is not in the dictionary: {normalized}")
    reference = "; ".join(
        item["definition"] for item in entry["definitions"][:3]
    )
    prompt = (
        f"Word: '{normalized}'. Reference definitions: {reference}. "
        f"Learner's recalled meaning: '{answer}'. In 1-2 short sentences, "
        "say Correct, Close, or Wrong, then clarify briefly. Be encouraging."
    )
    return ask_llm(
        prompt,
        system="You are a strict, encouraging English coach.",
        timeout=20,
        max_tokens=250,
    )


def get_statistics(database: Database | None = None) -> dict[str, Any]:
    return (database or default_database()).get_stats()


def test_ai_connection(
    endpoint: str,
    model: str,
) -> dict[str, str]:
    status = api_key_status()
    if status.get("error"):
        raise RuntimeError(status["error"])
    if not status["configured"]:
        raise ValueError("Add an API key in AI settings before testing the connection")
    model = os.environ.get("FLA_MODEL") or model
    response = ask_llm(
        "Reply with exactly: OK",
        system="You are testing an API connection. Reply only with OK.",
        model=model,
        timeout=20,
        max_tokens=20,
        endpoint=endpoint,
    )
    if not response:
        raise RuntimeError(
            "The API did not return a response. Check the endpoint, model, key, and network."
        )
    return {"message": "Connection succeeded", "response": response}


def load_interactive_document(
    file_path: str,
    page_from: int | None = None,
    page_to: int | None = None,
    database: Database | None = None,
) -> dict[str, Any]:
    return build_interactive_document(
        file_path,
        page_from,
        page_to,
        database or default_database(),
    )


def load_interactive_chunk(
    file_path: str,
    range_start: int,
    range_end: int,
    start_page: int,
    page_bytes_hint: int,
    database: Database | None = None,
) -> dict[str, Any]:
    return build_interactive_chunk(
        file_path,
        range_start,
        range_end,
        start_page,
        page_bytes_hint,
        database or default_database(),
    )


def lookup_context(
    word: str,
    sentence: str,
    source_path: str,
    source_reference: str = "",
    database: Database | None = None,
    baseline_meanings: list[str] | None = None,
) -> dict[str, Any]:
    normalized = word.strip().lower()
    context_sentence = sentence.strip()
    if not normalized:
        raise ValueError("Word must not be empty")
    if not context_sentence:
        raise ValueError("A surrounding sentence or paragraph is required")
    store = database or default_database()
    hash_value = context_hash(source_path, source_reference, context_sentence)
    entry = store.get_word(normalized)
    reference = "; ".join(
        meaning.strip() for meaning in (baseline_meanings or []) if meaning.strip()
    )
    if not reference and entry and entry.get("definitions"):
        reference = "; ".join(
            item["definition"] for item in entry["definitions"][:3]
        )

    prompt = (
        f"Word: '{normalized}'. "
        f"Sentence: '{context_sentence}'. "
        f"Source: '{source_reference or source_path}'. "
        f"Baseline meaning: '{reference or 'not cached'}'. "
        "Use the reference meanings as candidate senses when available. "
        "Explain the passage-specific sense in 1-2 concise English sentences, "
        "then provide one natural English example sentence. "
        "Use exactly:\nDefinition: ...\nExample: ..."
    )
    response = ask_llm(
        prompt,
        system="You are a concise English-only reading coach.",
        timeout=30,
        max_tokens=300,
    )
    definition = ""
    example = ""
    if response:
        for line in response.splitlines():
            if line.lower().startswith("definition:"):
                definition = line.split(":", 1)[1].strip()
            elif line.lower().startswith("example:"):
                example = line.split(":", 1)[1].strip()
    if not definition:
        definition = reference or "Meaning could not be generated for this passage."
    context = store.save_context(
        normalized,
        hash_value,
        definition,
        example,
        context_sentence,
        source_path,
        source_reference,
    )
    context["word"] = normalized
    return context


def queue_review_word(
    word: str,
    database: Database | None = None,
) -> dict[str, Any]:
    store = database or default_database()
    normalized = word.strip().lower()
    if not normalized:
        raise ValueError("Word must not be empty")
    if store.get_srs_state(normalized) is None:
        entry = store.get_word(normalized)
        if entry is None:
            store.save_word(normalized, [])
        store.save_srs_state(
            normalized,
            {
                "repetitions": 0,
                "ease_factor": 2.5,
                "interval": 0,
                "due_date": datetime.date.today().isoformat(),
                "last_reviewed": None,
            },
        )
    return {"word": normalized, "queued": True}


def deny_review_word(
    word: str,
    database: Database | None = None,
) -> dict[str, Any]:
    store = database or default_database()
    normalized = word.strip().lower()
    removed = store.remove_srs_state(normalized)
    return {"word": normalized, "removed": removed}


def export_interactive_markdown(
    source_path: str,
    label: str,
    paragraphs: list[dict[str, Any]],
    bands: list[str],
    database: Database | None = None,
) -> dict[str, str]:
    store = database or default_database()
    markdown = export_markdown(
        source_path,
        label,
        paragraphs,
        bands,
        store,
    )
    return {"markdown": markdown}


def export_document_markdown(
    file_path: str,
    page_from: int | None,
    page_to: int | None,
    bands: list[str],
    database: Database | None = None,
) -> dict[str, str]:
    path = Path(file_path).expanduser()
    paragraphs = load_document_paragraphs(str(path), page_from, page_to)
    return export_interactive_markdown(
        str(path.resolve()),
        path.name,
        paragraphs,
        bands,
        database,
    )
