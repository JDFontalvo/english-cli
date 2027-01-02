from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable


def extract_text(
    filepath: str | Path,
    start_page: int | None = None,
    end_page: int | None = None,
) -> str:
    path = Path(filepath).expanduser()
    if not path.is_file():
        raise FileNotFoundError(str(path))

    if path.suffix.lower() != ".pdf":
        return path.read_text(encoding="utf-8", errors="ignore")

    if shutil.which("pdftotext"):
        command = ["pdftotext"]
        if start_page:
            command += ["-f", str(start_page)]
        if end_page:
            command += ["-l", str(end_page)]
        command += [str(path), "-"]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0:
            return result.stdout

    try:
        from pypdf import PdfReader
    except ImportError:
        PdfReader = None

    if PdfReader is not None:
        reader = PdfReader(str(path))
        return _read_pdf_pages(reader.pages, start_page, end_page)

    try:
        import pdfplumber
    except ImportError:
        raise RuntimeError(
            "PDF extraction requires pdftotext, pypdf, or pdfplumber "
            "(install with 'pip install english-cli[pdf]' or '[pdf-plumber]')."
        )

    with pdfplumber.open(str(path)) as pdf:
        pages = pdf.pages
        return _read_pdf_pages(pages, start_page, end_page)


def pdf_page_count(filepath: str | Path) -> int:
    path = Path(filepath).expanduser()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if path.suffix.lower() != ".pdf":
        raise ValueError("Page counts are available only for PDF files")

    if shutil.which("pdfinfo"):
        result = subprocess.run(
            ["pdfinfo", str(path)], capture_output=True, text=True
        )
        if result.returncode == 0:
            match = re.search(r"^Pages:\s+(\d+)\s*$", result.stdout, re.MULTILINE)
            if match:
                return int(match.group(1))

    try:
        from pypdf import PdfReader
    except ImportError:
        PdfReader = None
    if PdfReader is not None:
        return len(PdfReader(str(path)).pages)

    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError(
            "PDF paging requires pdfinfo, pypdf, or pdfplumber."
        ) from exc

    with pdfplumber.open(str(path)) as pdf:
        return len(pdf.pages)


def extract_pdf_pages(
    filepath: str | Path,
    start_page: int,
    end_page: int,
) -> list[str]:
    path = Path(filepath).expanduser()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if path.suffix.lower() != ".pdf":
        raise ValueError("Page extraction is available only for PDF files")
    if start_page < 1 or end_page < start_page:
        raise ValueError("Invalid PDF page range")

    expected_pages = end_page - start_page + 1
    if shutil.which("pdftotext"):
        result = subprocess.run(
            [
                "pdftotext",
                "-f",
                str(start_page),
                "-l",
                str(end_page),
                str(path),
                "-",
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            pages = result.stdout.split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            return (pages + [""] * expected_pages)[:expected_pages]

    try:
        from pypdf import PdfReader
    except ImportError:
        PdfReader = None
    if PdfReader is not None:
        reader = PdfReader(str(path))
        return [
            reader.pages[index].extract_text() or ""
            for index in range(start_page - 1, min(end_page, len(reader.pages)))
        ] + [""] * max(0, end_page - len(reader.pages))

    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError(
            "PDF extraction requires pdftotext, pypdf, or pdfplumber "
            "(install with 'pip install english-cli[pdf]' or '[pdf-plumber]')."
        ) from exc

    with pdfplumber.open(str(path)) as pdf:
        pages = pdf.pages[start_page - 1:min(end_page, len(pdf.pages))]
        texts = [page.extract_text() or "" for page in pages]
    return texts + [""] * max(0, expected_pages - len(texts))


def _read_pdf_pages(pages: Iterable, start_page: int | None, end_page: int | None) -> str:
    first = max((start_page or 1) - 1, 0)
    last = len(pages) if end_page is None else min(end_page, len(pages))
    chunks = []
    for page in pages[first:last]:
        text = page.extract_text()
        if text:
            chunks.append(text)
    return "\n".join(chunks)
