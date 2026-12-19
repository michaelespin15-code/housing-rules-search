import json

from housing_search.answer import REFUSAL, answer_question, check_citations, squash
from housing_search.ingest import build_chunks
from tests.conftest import FakeClient

QUOTE = "The owner must return the deposit within 14 days after the tenant moves out"


def hits_for(pages):
    return build_chunks(pages, 0)[:3]


def reply(**fields):
    return json.dumps({"supported": True, "answer": "Fourteen days.", **fields})


def good_reply():
    return reply(citations=[{"passage": "P2", "quote": QUOTE}])


def test_valid_citation_gives_answer_with_page_link_and_edition(pages, fake_sources):
    result = answer_question("deposit?", hits_for(pages), FakeClient([good_reply()]), fake_sources)
    assert result["answered"]
    assert "guide-a" not in result["text"] and "edition 2020" in result["text"]
    assert "https://example.test/a.pdf#page=2" in result["text"]
    assert "not legal advice" in result["text"].lower()
    assert result["cited"] == [{"doc": "guide-a", "page": 2}]


def test_quote_not_in_passage_is_refused(pages, fake_sources):
    bad = reply(citations=[{"passage": "P2", "quote": "The owner may keep the whole deposit for any reason"}])
    assert answer_question("deposit?", hits_for(pages), FakeClient([bad]), fake_sources)["text"] == REFUSAL


def test_quote_from_a_different_passage_than_cited_is_refused(pages, fake_sources):
    wrong_label = reply(citations=[{"passage": "P1", "quote": QUOTE}])
    assert not answer_question("deposit?", hits_for(pages), FakeClient([wrong_label]), fake_sources)["answered"]


def test_passage_that_was_never_retrieved_is_refused(pages, fake_sources):
    ghost = reply(citations=[{"passage": "P9", "quote": QUOTE}])
    assert not answer_question("deposit?", hits_for(pages), FakeClient([ghost]), fake_sources)["answered"]


def test_answer_without_citations_is_refused(pages, fake_sources):
    assert not answer_question("deposit?", hits_for(pages), FakeClient([reply(citations=[])]), fake_sources)["answered"]


def test_one_bad_citation_among_good_ones_refuses_the_whole_answer(pages, fake_sources):
    mixed = reply(citations=[{"passage": "P2", "quote": QUOTE}, {"passage": "P2", "quote": "invented words that are not on the page"}])
    assert not answer_question("deposit?", hits_for(pages), FakeClient([mixed]), fake_sources)["answered"]


def test_too_short_quote_is_refused(pages, fake_sources):
    short = reply(citations=[{"passage": "P2", "quote": "deposit"}])
    assert not answer_question("deposit?", hits_for(pages), FakeClient([short]), fake_sources)["answered"]


def test_unsupported_and_garbage_replies_are_refused(pages, fake_sources):
    for raw in [json.dumps({"supported": False}), "not json at all", "[1, 2]", json.dumps({"supported": True, "citations": [{"passage": "P2", "quote": QUOTE}]})]:
        assert answer_question("q", hits_for(pages), FakeClient([raw]), fake_sources)["text"] == REFUSAL


def test_malformed_citation_entries_do_not_crash(pages):
    assert check_citations({"supported": True, "answer": "x", "citations": ["P2"]}, hits_for(pages)) is None


def test_quote_match_ignores_spacing_case_and_punctuation():
    assert squash("New Y ork, City") == squash("new york city")


def test_prompt_contains_edition_and_page(pages, fake_sources):
    from housing_search.answer import build_messages
    user = build_messages("q", hits_for(pages), fake_sources)[1]["content"]
    assert "edition 2020), page 2" in user and "[P1]" in user


def test_a_refusal_says_whether_the_model_or_the_code_check_refused(pages, fake_sources):
    hits = pages[:1]
    by_model = answer_question("q", hits, FakeClient([json.dumps({"supported": False})]), fake_sources)
    bad_quote = {"supported": True, "answer": "a", "citations": [{"passage": "P1", "quote": "words that are not on that page at all"}]}
    by_check = answer_question("q", hits, FakeClient([json.dumps(bad_quote)]), fake_sources)
    assert (by_model["refused_by"], by_check["refused_by"]) == ("model", "code check")


def test_answered_result_lists_each_citation_with_its_page_in_the_models_order(pages, fake_sources):
    hits = hits_for(pages)
    two = reply(citations=[{"passage": "P2", "quote": QUOTE}, {"passage": "P1", "quote": "When the outside temperature falls below 55 degrees"}])
    result = answer_question("q", hits, FakeClient([two]), fake_sources)
    assert result["citations"] == [{"doc": "guide-a", "page": 2, "quote": QUOTE},
                                   {"doc": "guide-a", "page": 1, "quote": "When the outside temperature falls below 55 degrees"}]
    assert result["cited"] == [{"doc": "guide-a", "page": 2}, {"doc": "guide-a", "page": 1}]
