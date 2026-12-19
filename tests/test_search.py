import numpy as np

from housing_search.ingest import build_chunks
from housing_search.search import Bm25, SearchIndex, collapse_to_pages, fuse, normalize_rows, rank_by_score, tokenize
from tests.conftest import FakeClient


def make_index(pages, with_vectors=True):
    chunks = build_chunks(pages, 0)
    vectors = None
    if with_vectors:
        vectors = normalize_rows(np.asarray(FakeClient().embed([c["text"] for c in chunks]), dtype=np.float32))
    return SearchIndex(chunks, vectors)


def test_tokenize_drops_stopwords_and_plurals():
    assert tokenize("The deposits of the tenants") == ["deposit", "tenant"]


def test_bm25_prefers_the_page_with_the_rare_words(pages):
    index = make_index(pages, with_vectors=False)
    hits = index.search("security deposit return", "keyword", k=3)
    assert (hits[0]["doc"], hits[0]["page"]) == ("guide-a", 2)


def test_bm25_scores_zero_when_no_word_matches(pages):
    scores = Bm25([c["text"] for c in build_chunks(pages, 0)]).scores("zebra")
    assert rank_by_score(scores, 5) == []


def test_vector_search_finds_the_overlapping_page(pages):
    index = make_index(pages)
    query = "window guards child"
    hits = index.search(query, "vector", k=1, query_vector=FakeClient.vector(query))
    assert (hits[0]["doc"], hits[0]["page"]) == ("guide-b", 1)


def test_fuse_rewards_agreement():
    assert fuse([[1, 2, 3], [2, 9, 8]], 3)[0] == 2
    assert fuse([[5], [6]], 5) == [5, 6]


def test_hybrid_returns_a_page_either_list_found(pages):
    index = make_index(pages)
    query = "late fee"
    hits = index.search(query, "hybrid", k=2, query_vector=FakeClient.vector(query))
    assert ("guide-b", 2) in {(h["doc"], h["page"]) for h in hits}


def test_collapse_keeps_one_chunk_per_page():
    chunks = [{"doc": "d", "page": 1, "text": "a"}, {"doc": "d", "page": 1, "text": "b"}, {"doc": "d", "page": 2, "text": "c"}]
    hits = collapse_to_pages(chunks, [0, 1, 2], 5)
    assert [h["text"] for h in hits] == ["a", "c"]


def test_keyword_works_without_vectors(pages):
    assert make_index(pages, with_vectors=False).search("pets lease", "keyword", k=1)[0]["page"] == 3
