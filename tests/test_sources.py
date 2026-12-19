import hashlib
import re

from housing_search import sources
from housing_search.sources import load_sources


def test_every_source_has_url_edition_and_checksum():
    for source in load_sources():
        assert source["url"].startswith("https://")
        assert source["edition"] and re.fullmatch(r"[0-9a-f]{64}", source["sha256"])


def test_source_ids_and_files_are_unique():
    sources = load_sources()
    assert len({s["id"] for s in sources}) == len({s["file"] for s in sources}) == len(sources)


def test_download_passes_when_every_checksum_matches(tmp_path, monkeypatch):
    body = b"the listed document"
    monkeypatch.setattr(sources, "PDF_DIR", tmp_path)
    monkeypatch.setattr(sources, "fetch", lambda url: body)
    monkeypatch.setattr(sources, "load_sources", lambda: [{"id": "x", "file": "x.pdf", "url": "https://example.test/x.pdf",
                                                           "sha256": hashlib.sha256(body).hexdigest()}])
    sources.download_all()
