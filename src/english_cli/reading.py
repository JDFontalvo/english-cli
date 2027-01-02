from __future__ import annotations

import hashlib
import html
import re
from pathlib import Path
from typing import Any, Iterable

from .filtering import STOPWORDS
from .pdf_adapter import extract_pdf_pages, extract_text, pdf_page_count
from .storage import Database
from .wordnet import lookup_meanings

INTERACTIVE_CHUNK_TARGET_BYTES = 64 * 1024
INTERACTIVE_CHUNK_MAX_PAGES = 10
DEFAULT_PAGE_BYTES_HINT = 6 * 1024

CEFR_COLORS = {
    "A1": "#dbeafe",
    "A2": "#ccfbf1",
    "B1": "#bfdbfe",
    "B2": "#fed7aa",
    "C1": "#fde68a",
    "C1+": "#fecaca",
}

CEFR_MAP = {
    "a": "A1", "able": "A2", "about": "A1", "after": "A2",
    "again": "A1", "air": "A1", "amber": "B1", "answer": "A1",
    "because": "A2", "before": "A2", "between": "A2", "bread": "A1",
    "beautiful": "A2", "carry": "A2", "cedar": "B1", "change": "A2",
    "choose": "A2", "complete": "B1", "cultivate": "C1", "day": "A1",
    "discover": "B1", "elusive": "C1", "example": "A2", "family": "A1",
    "friend": "A1", "gregarious": "C1+", "happy": "A1", "indulge": "C1",
    "learn": "A1", "morning": "A1", "perpetuate": "C1+", "reader": "A2",
    "resilient": "B2", "solitude": "B2", "subside": "C1", "serendipity": "C1",
    "thought": "A2", "ubiquitous": "C1+", "word": "A1", "ambience": "B2",
    "arduous": "C1", "compunction": "C1+", "strenuous": "C1",
}


def deterministic_cefr(word: str) -> str:
    normalized = word.strip().lower()
    if normalized in CEFR_MAP:
        return CEFR_MAP[normalized]
    length = len(normalized)
    if length <= 4:
        return "A1"
    if length <= 6:
        return "A2"
    if length <= 8:
        return "B1"
    if length <= 11:
        return "B2"
    if length <= 13:
        return "C1"
    return "C1+"


def load_document_text(
    file_path: str,
    page_from: int | None = None,
    page_to: int | None = None,
) -> str:
    path = Path(file_path).expanduser()
    if not path.is_file():
        raise ValueError("Choose an existing document")
    if path.suffix.lower() not in {".pdf", ".txt", ".md"}:
        raise ValueError("Choose a PDF, TXT, or Markdown file")
    if path.suffix.lower() == ".pdf":
        return extract_text(path, page_from, page_to)
    return path.read_text(encoding="utf-8", errors="replace")


def split_paragraphs(text: str) -> list[dict[str, Any]]:
    raw_paragraphs = re.split(r"\n\s*\n", text)
    paragraphs = []
    for index, raw in enumerate(raw_paragraphs, 1):
        paragraph = re.sub(r"\s+", " ", raw).strip()
        if paragraph:
            paragraphs.append({"number": index, "text": paragraph})
    if not paragraphs:
        raise ValueError("No readable text was found in the selected document")
    return paragraphs


def context_hash(source_path: str, source_reference: str, sentence: str) -> str:
    payload = f"{source_path}|{source_reference}|{sentence.strip()}"
    return "#" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


def build_interactive_document(
    file_path: str,
    page_from: int | None,
    page_to: int | None,
    database: Database,
) -> dict[str, Any]:
    path = Path(file_path).expanduser()
    if path.suffix.lower() == ".pdf":
        total_pages = pdf_page_count(path)
        range_start = page_from if page_from is not None else 1
        range_end = page_to if page_to is not None else total_pages
        if range_start < 1 or range_end < range_start or range_end > total_pages:
            raise ValueError(f"PDF page range must be between 1 and {total_pages}")
        return build_interactive_chunk(
            str(path),
            range_start,
            range_end,
            range_start,
            page_bytes_hint=DEFAULT_PAGE_BYTES_HINT,
            database=database,
            initial_page=True,
        )

    text = load_document_text(str(path), page_from, page_to)
    paragraphs = split_paragraphs(text)
    return _interactive_payload(path, paragraphs, database, page_from, page_to)


def build_interactive_chunk(
    file_path: str,
    range_start: int,
    range_end: int,
    start_page: int,
    page_bytes_hint: int,
    database: Database,
    initial_page: bool = False,
) -> dict[str, Any]:
    path = Path(file_path).expanduser()
    if not path.is_file() or path.suffix.lower() != ".pdf":
        raise ValueError("Interactive page chunks require an existing PDF")
    total_pages = pdf_page_count(path)
    if (
        range_start < 1
        or range_end < range_start
        or range_end > total_pages
        or start_page < range_start
        or start_page > range_end
    ):
        raise ValueError(f"PDF page range must be between 1 and {total_pages}")

    if initial_page:
        requested_pages = 1
    else:
        estimated_page_bytes = max(1, page_bytes_hint or DEFAULT_PAGE_BYTES_HINT)
        requested_pages = min(
            INTERACTIVE_CHUNK_MAX_PAGES,
            max(1, INTERACTIVE_CHUNK_TARGET_BYTES // estimated_page_bytes),
        )
    requested_end = min(range_end, start_page + requested_pages - 1)
    page_texts = extract_pdf_pages(path, start_page, requested_end)
    accepted_pages: list[tuple[int, str]] = []
    accumulated_bytes = 0
    for offset, page_text in enumerate(page_texts):
        page_bytes = len(page_text.encode("utf-8"))
        if accepted_pages and accumulated_bytes + page_bytes > INTERACTIVE_CHUNK_TARGET_BYTES:
            break
        accepted_pages.append((start_page + offset, page_text))
        accumulated_bytes += page_bytes

    paragraphs = []
    paragraph_number = 0
    for page_number, page_text in accepted_pages:
        page_paragraphs = split_paragraphs(page_text) if page_text.strip() else []
        for paragraph in page_paragraphs:
            paragraph_number += 1
            paragraphs.append({
                "number": paragraph_number,
                "page_number": page_number,
                "text": paragraph["text"],
            })

    actual_end = accepted_pages[-1][0] if accepted_pages else start_page
    chunk = {
        "start_page": start_page,
        "end_page": actual_end,
        "total_pages": total_pages,
        "range_start": range_start,
        "range_end": range_end,
        "page_count": len(accepted_pages),
        "text_bytes": accumulated_bytes,
        "average_page_bytes": (
            max(1, accumulated_bytes // len(accepted_pages)) if accepted_pages else 1
        ),
        "has_previous": start_page > range_start,
        "has_next": actual_end < range_end,
    }
    return _interactive_payload(path, paragraphs, database, range_start, range_end, chunk)


def _interactive_payload(
    path: Path,
    paragraphs: list[dict[str, Any]],
    database: Database,
    page_from: int | None,
    page_to: int | None,
    chunk: dict[str, Any] | None = None,
) -> dict[str, Any]:
    known = database.known_words()
    highlighted: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    srs_states: dict[str, dict[str, Any] | None] = {}

    for paragraph in paragraphs:
        for match in re.finditer(r"\b[A-Za-z][A-Za-z'-]{2,}\b", paragraph["text"]):
            word = match.group(0).lower()
            if word in STOPWORDS or word in known:
                continue
            if word in highlighted:
                counts[word] += 1
                highlighted[word]["count"] = counts[word]
                continue
            if word not in srs_states:
                srs_states[word] = database.get_srs_state(word)
            state = srs_states[word]
            if state and int(state["interval"]) >= 7:
                continue
            counts[word] = 1
            cefr = deterministic_cefr(word)
            saved_word = database.get_word(word)
            meanings = lookup_meanings(word)
            if not meanings:
                meanings = (saved_word or {}).get("definitions", [])
            highlighted[word] = {
                "word": word,
                "cefr": cefr,
                "count": counts[word],
                "basic_definitions": meanings,
                "basic_definition": meanings[0]["definition"] if meanings else "",
            }

    result = {
        "source_path": str(path.resolve()),
        "label": path.name,
        "page_from": page_from,
        "page_to": page_to,
        "paragraphs": paragraphs,
        "highlighted": highlighted,
        "palette": CEFR_COLORS,
    }
    if chunk is not None:
        result["chunk"] = chunk
    return result


def load_document_paragraphs(
    file_path: str,
    page_from: int | None = None,
    page_to: int | None = None,
) -> list[dict[str, Any]]:
    path = Path(file_path).expanduser()
    if path.suffix.lower() != ".pdf":
        return split_paragraphs(load_document_text(str(path), page_from, page_to))
    total_pages = pdf_page_count(path)
    start_page = page_from if page_from is not None else 1
    end_page = page_to if page_to is not None else total_pages
    if start_page < 1 or end_page < start_page or end_page > total_pages:
        raise ValueError(f"PDF page range must be between 1 and {total_pages}")

    paragraphs = []
    number = 0
    for page_number, text in enumerate(
        extract_pdf_pages(path, start_page, end_page), start_page
    ):
        for paragraph in split_paragraphs(text) if text.strip() else []:
            number += 1
            paragraphs.append({
                "number": number,
                "page_number": page_number,
                "text": paragraph["text"],
            })
    if not paragraphs:
        raise ValueError("No readable text was found in the selected document or range")
    return paragraphs


def export_markdown(
    source_path: str,
    label: str,
    paragraphs: Iterable[dict[str, Any]],
    bands: Iterable[str],
    database: Database,
) -> str:
    shown_bands = {band for band in bands if band in CEFR_COLORS}
    lines = [
        f"# {html.escape(Path(label).stem.replace('_', ' ').title())}",
        "",
        f"> **Source:** `{html.escape(source_path)}`",
        f"> **Filter:** known words hidden | **Bands shown:** {'–'.join(sorted(shown_bands))}",
        "",
        "---",
        "",
    ]
    highlighted_total = 0
    context_queries = 0
    queued = 0
    denied = 0

    for paragraph in paragraphs:
        number = int(paragraph.get("number", 0))
        text = str(paragraph.get("text", ""))
        if number < 1:
            continue
        terms: list[str] = []
        def repl(match: re.Match[str]) -> str:
            nonlocal highlighted_total
            word = match.group(0).lower()
            if word in STOPWORDS or word not in database.word_keys():
                pass
            cefr = deterministic_cefr(word)
            if cefr not in shown_bands:
                return html.escape(match.group(0))
            entry = database.get_word(word)
            known = word in database.known_words()
            if known:
                return html.escape(match.group(0))
            state = database.get_srs_state(word)
            if state and int(state["interval"]) >= 7:
                return html.escape(match.group(0))
            highlighted_total += 1
            if word not in terms:
                terms.append(word)
            color = CEFR_COLORS[cefr]
            return (
                f'<span style="background:{color}; padding:1px 4px; '
                f'border-radius:4px">{html.escape(match.group(0))}</span> (**{cefr}**)'
            )

        rendered = re.sub(r"\b[A-Za-z][A-Za-z'-]{2,}\b", repl, text)
        page_number = paragraph.get("page_number")
        section = (
            f"Page {page_number} · Paragraph {number}"
            if page_number is not None
            else f"Paragraph {number}"
        )
        lines.extend([f"## {section}", "", rendered, "", f"### Basic Meanings ({section})"])

        if not terms:
            lines.extend(["", ""])
            continue
        for word in terms:
            cefr = deterministic_cefr(word)
            entry = database.get_word(word) or {}
            definitions = entry.get("definitions", [])
            if not definitions:
                definitions = lookup_meanings(word)
            meaning = "; ".join(
                item["definition"] for item in definitions[:8] if item.get("definition")
            )
            lines.append(f"- **{word}** `{cefr}` — {meaning or 'Meaning not yet cached.'}")
            contexts = entry.get("contexts", {})
            if contexts:
                latest = sorted(contexts.items())[-1][1]
                lines.append(
                    f"  - *Context query saved* (`{latest['source']['context_hash']}`): "
                    f"{latest['definition']}"
                )
                context_queries += len(contexts)
                state = database.get_srs_state(word)
                queued += 1 if state and int(state["repetitions"]) == 0 else 0
        lines.extend(["", "---", ""])

    lines.extend([
        "## Export Summary",
        f"- **Total highlighted words:** {highlighted_total}",
        f"- **Context queries saved:** {context_queries}",
        f"- **Auto-queued to SM-2:** {queued}",
        f"- **Denied via toast:** {denied}",
        "",
    ])
    return "\n".join(lines)
