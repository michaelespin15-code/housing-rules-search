import hashlib
import json

import pytest

from housing_search import ingest
from housing_search.ingest import build_chunks, chunk_page, clean_page_text, ingest_all, read_pages


def tiny_pdf(page_texts):
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(page_texts)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_texts)} >>")
    for i, text in enumerate(page_texts):
        content_id = 4 + 2 * i
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents {content_id} 0 R /Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>")
        stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    body, offsets = "%PDF-1.4\n", []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{obj}\nendobj\n"
    xref_at = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    body += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n"
    return body.encode()


def test_read_pages_keeps_page_order(tmp_path):
    pdf = tmp_path / "t.pdf"
    pdf.write_bytes(tiny_pdf(["first page words", "second page words"]))
    assert read_pages(pdf) == ["first page words", "second page words"]


def test_clean_page_text_joins_lines_and_hyphenated_breaks():
    assert clean_page_text("The ten-\nant  pays\nrent.") == "The tenant pays rent."


def test_whole_page_chunk_keeps_page_number(pages):
    chunks = chunk_page(pages[0], 0)
    assert len(chunks) == 1 and chunks[0]["page"] == 1 and chunks[0]["doc"] == "guide-a"


def test_chunks_never_cross_a_page_and_overlap():
    page = {"doc": "d", "page": 7, "text": " ".join(f"w{i}" for i in range(100))}
    chunks = chunk_page(page, 40, overlap_words=10)
    assert all(chunk["page"] == 7 for chunk in chunks)
    assert len(chunks) == 3
    assert chunks[0]["text"].split()[-10:] == chunks[1]["text"].split()[:10]
    assert chunks[-1]["text"].split()[-1] == "w99"


def test_empty_page_makes_no_chunk(pages):
    assert build_chunks([pages[-1]], 0) == []


def test_chunk_ids_are_unique(pages):
    chunks = build_chunks(pages, 0)
    assert len({chunk["id"] for chunk in chunks}) == len(chunks) == 5


def ingest_setup(tmp_path, monkeypatch, on_disk):
    listed = tiny_pdf(["listed words"])
    source = {"id": "doc-a", "file": "a.pdf", "url": "https://example.test/a.pdf", "sha256": hashlib.sha256(listed).hexdigest()}
    monkeypatch.setattr(ingest, "load_sources", lambda: [source])
    if on_disk is not None:
        (tmp_path / "a.pdf").write_bytes(listed if on_disk == "listed" else tiny_pdf(["changed words"]))
    return tmp_path / "pages.jsonl"


def test_ingest_reads_a_file_that_matches_its_checksum(tmp_path, monkeypatch):
    pages_file = ingest_setup(tmp_path, monkeypatch, "listed")
    assert ingest_all(tmp_path, pages_file) == 1
    assert json.loads(pages_file.read_text()) == {"doc": "doc-a", "page": 1, "text": "listed words"}


@pytest.mark.parametrize("on_disk", ["changed", None])
def test_ingest_refuses_a_changed_or_missing_file_and_names_it(tmp_path, monkeypatch, on_disk):
    pages_file = ingest_setup(tmp_path, monkeypatch, on_disk)
    pages_file.write_text("earlier pages\n")
    with pytest.raises(SystemExit) as stopped:
        ingest_all(tmp_path, pages_file)
    assert "doc-a" in str(stopped.value)
    assert pages_file.read_text() == "earlier pages\n"
