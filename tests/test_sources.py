import re

from housing_search.sources import load_sources


def test_every_source_has_url_edition_and_checksum():
    for source in load_sources():
        assert source["url"].startswith("https://")
        assert source["edition"] and re.fullmatch(r"[0-9a-f]{64}", source["sha256"])


def test_source_ids_and_files_are_unique():
    sources = load_sources()
    assert len({s["id"] for s in sources}) == len({s["file"] for s in sources}) == len(sources)
