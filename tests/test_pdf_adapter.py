import pytest

from english_cli import pdf_adapter


def test_pdf_page_count_and_range_extraction(tmp_path, monkeypatch):
    pypdf = pytest.importorskip("pypdf")
    document = tmp_path / "pages.pdf"
    writer = pypdf.PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=612, height=792)
    with document.open("wb") as target:
        writer.write(target)

    monkeypatch.setattr(pdf_adapter.shutil, "which", lambda command: None)

    assert pdf_adapter.pdf_page_count(document) == 3
    assert pdf_adapter.extract_pdf_pages(document, 2, 3) == ["", ""]
