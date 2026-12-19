import hashlib
import re

import pytest

from housing_search import sources
from housing_search.sources import load_sources


def test_every_source_has_url_edition_and_checksum():
    for source in load_sources():
        assert source["url"].startswith("https://")
        assert source["edition"] and re.fullmatch(r"[0-9a-f]{64}", source["sha256"])


def test_source_ids_and_files_are_unique():
    sources = load_sources()
    assert len({s["id"] for s in sources}) == len({s["file"] for s in sources}) == len(sources)


GOOD = b"the listed document"
BAD = b"a document the publisher changed"


def one_source():
    return [{"id": "x", "file": "x.pdf", "url": "https://example.test/x.pdf", "sha256": hashlib.sha256(GOOD).hexdigest()}]


@pytest.fixture
def download(tmp_path, monkeypatch):
    fetched = []
    monkeypatch.setattr(sources, "PDF_DIR", tmp_path)
    monkeypatch.setattr(sources, "load_sources", one_source)

    def run(*replies):
        queue = list(replies)
        monkeypatch.setattr(sources, "fetch", lambda url: fetched.append(url) or queue.pop(0))
        sources.download_all()

    run.fetched = fetched
    return run


def test_download_writes_a_document_that_matches_its_checksum(download, tmp_path):
    download(GOOD)
    assert [path.name for path in tmp_path.iterdir()] == ["x.pdf"]
    assert (tmp_path / "x.pdf").read_bytes() == GOOD


def test_bad_bytes_are_never_written(download, tmp_path):
    with pytest.raises(SystemExit) as stopped:
        download(BAD)
    assert list(tmp_path.iterdir()) == []
    assert "x" in str(stopped.value) and "publisher may have changed" in str(stopped.value)


def test_a_good_file_on_disk_is_not_fetched_again(download, tmp_path):
    (tmp_path / "x.pdf").write_bytes(GOOD)
    download()
    assert download.fetched == []


def test_a_bad_file_on_disk_is_replaced_by_a_good_fetch(download, tmp_path):
    (tmp_path / "x.pdf").write_bytes(BAD)
    download(GOOD)
    assert download.fetched == ["https://example.test/x.pdf"]
    assert (tmp_path / "x.pdf").read_bytes() == GOOD


def test_a_bad_file_on_disk_is_removed_when_the_fresh_bytes_fail_too(download, tmp_path):
    (tmp_path / "x.pdf").write_bytes(BAD)
    with pytest.raises(SystemExit):
        download(BAD)
    assert list(tmp_path.iterdir()) == []
    assert len(download.fetched) == 1


def test_the_message_does_not_say_nothing_was_kept_when_good_files_were(tmp_path, monkeypatch):
    other = b"another listed document"
    both = one_source() + [{"id": "y", "file": "y.pdf", "url": "https://example.test/y.pdf", "sha256": hashlib.sha256(other).hexdigest()}]
    monkeypatch.setattr(sources, "PDF_DIR", tmp_path)
    monkeypatch.setattr(sources, "load_sources", lambda: both)
    monkeypatch.setattr(sources, "fetch", lambda url: other if url.endswith("y.pdf") else BAD)
    with pytest.raises(SystemExit) as stopped:
        sources.download_all()
    assert (tmp_path / "y.pdf").read_bytes() == other and not (tmp_path / "x.pdf").exists()
    assert "nothing was kept" not in str(stopped.value)
    assert "the files that differ were not kept" in str(stopped.value)


def test_a_failed_fetch_leaves_no_half_written_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "PDF_DIR", tmp_path)
    monkeypatch.setattr(sources, "load_sources", one_source)

    def broken(url):
        raise OSError("connection reset")

    monkeypatch.setattr(sources, "fetch", broken)
    with pytest.raises(OSError):
        sources.download_all()
    assert list(tmp_path.iterdir()) == []
