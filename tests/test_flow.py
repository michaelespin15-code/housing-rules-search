import json

import pytest

from housing_search.answer import REFUSAL, answer_question
from housing_search.evalrun import embed_questions, retrieval_table, run_answers
from housing_search.ingest import build_chunks
from housing_search.search import METHODS, SearchIndex, normalize_rows
from housing_search.sources import download_all, load_sources
from tests.conftest import FakeClient
import numpy as np

QUESTIONS = [
    {"id": "t1", "split": "dev", "category": "single", "question": "How many days to return the security deposit?", "expected": ["guide-a:2"], "answer_contains": ["14 days"]},
    {"id": "t2", "split": "test", "category": "unanswerable", "question": "What is the parking fee?", "expected": ["refuse"], "answer_contains": None},
]


def build(pages, tmp_path):
    chunks = build_chunks(pages, 0)
    client = FakeClient(tmp_path=tmp_path)
    vectors = normalize_rows(np.asarray(client.embed([c["text"] for c in chunks]), dtype=np.float32))
    return SearchIndex(chunks, vectors), client


def test_retrieval_table_skips_refusals_and_scores_each_method(pages, tmp_path):
    index, client = build(pages, tmp_path)
    cache = embed_questions(QUESTIONS, client, tmp_path / "q.json")
    table = retrieval_table(QUESTIONS, index, cache)
    assert set(table) == {"t1"} and set(table["t1"]) == set(METHODS)
    assert table["t1"]["keyword"]["hit5"]


def test_query_vectors_are_cached_on_disk(pages, tmp_path):
    client = FakeClient(tmp_path=tmp_path)
    embed_questions(QUESTIONS, client, tmp_path / "q.json")
    assert len(json.loads((tmp_path / "q.json").read_text())) == 2


def test_run_answers_with_a_fake_model_covers_every_method_and_run(pages, tmp_path, fake_sources, monkeypatch):
    monkeypatch.setattr("housing_search.evalrun.source_by_id", lambda: fake_sources)
    index, client = build(pages, tmp_path)
    quote = "The owner must return the deposit within 14 days after the tenant moves out"
    client.replies = [json.dumps({"supported": True, "answer": "14 days", "citations": [{"passage": "P1", "quote": quote}]})] * 20
    cache = embed_questions(QUESTIONS, client, tmp_path / "q.json")
    records = run_answers(QUESTIONS, index, cache, client, runs=2)
    assert len(records) == 2 * len(METHODS) * len(QUESTIONS)
    assert all(r["status"] == "ok" for r in records)


def test_spend_ceiling_stops_the_run_and_marks_records(pages, tmp_path, fake_sources, monkeypatch):
    monkeypatch.setattr("housing_search.evalrun.source_by_id", lambda: fake_sources)
    index, client = build(pages, tmp_path)
    client.ledger.ceiling = 0.0
    original_chat = client.chat

    def guarded(messages, **kw):
        client.ledger.allow("gpt-4o-mini", 100, 350)
        return original_chat(messages, **kw)

    client.chat = guarded
    records = run_answers(QUESTIONS, index, {}, client, runs=1)
    assert {r["status"] for r in records} == {"ceiling"}


def test_refusal_text_when_nothing_was_retrieved(fake_sources):
    result = answer_question("q", [], FakeClient([json.dumps({"supported": True, "answer": "x", "citations": [{"passage": "P1", "quote": "a quote that cannot exist"}]})]), fake_sources)
    assert result["text"] == REFUSAL


def test_download_flags_a_changed_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("housing_search.sources.PDF_DIR", tmp_path)
    monkeypatch.setattr("housing_search.sources.fetch", lambda url: b"not the listed bytes")
    with pytest.raises(SystemExit) as stopped:
        download_all()
    out = capsys.readouterr().out
    assert out.count("CHANGED since listed") == len(load_sources())
    assert all(source["id"] in str(stopped.value) for source in load_sources())
