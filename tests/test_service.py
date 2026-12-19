import json
import subprocess
import sys

import numpy as np

from housing_search.answer import REFUSAL
from housing_search.ingest import build_chunks
from housing_search.search import SearchIndex, normalize_rows
from housing_search.service import ask
from tests.conftest import FakeClient

HEAT_QUOTE = "apartments must be at least 68 degrees"
DEPOSIT_QUOTE = "The owner must return the deposit within 14 days after the tenant moves out"
ITEMIZED_QUOTE = "give an itemized list of any deductions"
HEAT_WORDS = HEAT_QUOTE + "."
ITEMIZED_WORDS = ITEMIZED_QUOTE + "."
QUESTION = "heat and security deposit rules"


def build_index(pages):
    chunks = build_chunks(pages, 0)
    vectors = normalize_rows(np.asarray(FakeClient().embed([chunk["text"] for chunk in chunks]), dtype=np.float32))
    return SearchIndex(chunks, vectors)


def label_for(index, doc, page):
    hits = index.search(QUESTION, "vector", k=5, query_vector=FakeClient.vector(QUESTION))
    return f"P{[(hit['doc'], hit['page']) for hit in hits].index((doc, page)) + 1}"


def reply(index, quotes):
    citations = [{"passage": label_for(index, doc, page), "quote": quote} for doc, page, quote in quotes]
    return json.dumps({"supported": True, "answer": "Heat from October, deposit in 14 days.", "citations": citations})


def test_each_source_carries_its_own_quote(pages, fake_sources):
    index = build_index(pages)
    raw = reply(index, [("guide-a", 2, DEPOSIT_QUOTE), ("guide-a", 1, HEAT_QUOTE)])
    result = ask(QUESTION, index, FakeClient([raw]), fake_sources)
    assert result["status"] == "answered"
    assert [(s["page"], s["quote"]) for s in result["sources"]] == [(2, DEPOSIT_QUOTE), (1, HEAT_WORDS)]
    assert result["sources"][0] == {"title": "Guide A", "publisher": "Test Agency", "edition": "2020",
                                    "page": 2, "url": "https://example.test/a.pdf#page=2", "quote": DEPOSIT_QUOTE}
    assert "not legal advice" in result["notice"].lower()


def test_two_quotes_on_one_page_stay_two_sources(pages, fake_sources):
    index = build_index(pages)
    raw = reply(index, [("guide-a", 2, DEPOSIT_QUOTE), ("guide-a", 2, ITEMIZED_QUOTE)])
    result = ask(QUESTION, index, FakeClient([raw]), fake_sources)
    assert [s["quote"] for s in result["sources"]] == [DEPOSIT_QUOTE, ITEMIZED_WORDS]
    assert [s["page"] for s in result["sources"]] == [2, 2]


def test_uncited_answer_is_refused(pages, fake_sources):
    index = build_index(pages)
    raw = json.dumps({"supported": True, "citations": [{"passage": "P1", "quote": DEPOSIT_QUOTE}]})
    result = ask(QUESTION, index, FakeClient([raw]), fake_sources)
    assert result["status"] == "refused" and result["message"] == REFUSAL
    assert "sources" not in result and "not legal advice" in result["notice"].lower()


def test_search_imports_without_pypdf():
    code = "import sys; sys.modules['pypdf'] = None; import housing_search.search, housing_search.service"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


def test_blank_answer_is_refused(pages, fake_sources):
    index = build_index(pages)
    raw = json.dumps({"supported": True, "answer": "   ",
                      "citations": [{"passage": label_for(index, "guide-a", 2), "quote": DEPOSIT_QUOTE}]})
    result = ask(QUESTION, index, FakeClient([raw]), fake_sources)
    assert result["status"] == "refused" and result["message"] == REFUSAL
    assert "sources" not in result and "answer" not in result


def test_a_refusal_says_who_refused(pages, fake_sources):
    index = build_index(pages)
    by_model = ask(QUESTION, index, FakeClient([json.dumps({"supported": False})]), fake_sources)
    by_check = ask(QUESTION, index, FakeClient(["not json"]), fake_sources)
    blank = json.dumps({"supported": True, "answer": " ",
                        "citations": [{"passage": label_for(index, "guide-a", 2), "quote": DEPOSIT_QUOTE}]})
    by_blank = ask(QUESTION, index, FakeClient([blank]), fake_sources)
    assert [r["refused_by"] for r in (by_model, by_check, by_blank)] == ["model", "code check", "code check"]
