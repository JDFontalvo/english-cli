from __future__ import annotations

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


def _read_pdf_pages(pages: Iterable, start_page: int | None, end_page: int | None) -> str:
    first = max((start_page or 1) - 1, 0)
    last = len(pages) if end_page is None else min(end_page, len(pages))
    chunks = []
    for page in pages[first:last]:
        text = page.extract_text()
        if text:
            chunks.append(text)
    return "\n".join(chunks)
