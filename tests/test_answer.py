import json

import pytest

from housing_search.answer import REFUSAL, answer_question, check_citations, document_words, find_quote, squash
from housing_search.evalrun import load_results
from housing_search.ingest import build_chunks, load_pages
from housing_search.paths import PAGES_FILE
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


LATE_PAGE = "Rent is due on the first. The most your landlord can charge as a late fee is $50 or 5% of your monthly rent, whichever is less, unless the lease says otherwise. If the landlord refuses to take rent you may pay by check."


def test_document_words_restores_the_documents_capital():
    assert document_words("a late fee is $50 or 5% of your monthly rent", LATE_PAGE) == "a late fee is $50 or 5% of your monthly rent"
    assert document_words("the most your landlord can charge as a late fee", LATE_PAGE) == "The most your landlord can charge as a late fee"


def test_document_words_uses_the_documents_quote_marks():
    page = "The tenant\u2019s deposit is \u201cheld in trust\u201d by the owner until the lease ends."
    assert document_words("The tenant's deposit is \"held in trust\" by the owner", page) == "The tenant\u2019s deposit is \u201cheld in trust\u201d by the owner"


def test_document_words_adds_no_period_where_the_sentence_goes_on():
    quote = "The most your landlord can charge as a late fee is $50 or 5% of your monthly rent, whichever is less."
    assert document_words(quote, LATE_PAGE) == "The most your landlord can charge as a late fee is $50 or 5% of your monthly rent, whichever is less"


def test_document_words_keeps_the_period_where_the_document_has_one():
    assert document_words("Rent is due on the first", LATE_PAGE) == "Rent is due on the first."
    assert document_words("Rent is due on the first.", LATE_PAGE) == "Rent is due on the first."


def test_document_words_keeps_a_question_mark_and_an_exclamation_mark():
    page = "Can the owner enter? Yes! Only with notice."
    assert document_words("Can the owner enter", page) == "Can the owner enter?"
    assert document_words("Yes", page) == "Yes!"


def test_document_words_brings_back_a_dropped_dollar_sign_and_percent_sign():
    assert document_words("50 or 5 of your monthly rent", LATE_PAGE) == "$50 or 5% of your monthly rent"


def test_document_words_brings_back_a_degree_sign():
    page = "Heat must reach 68\u00b0 at night. Then 68\u00b0F by day."
    assert document_words("Heat must reach 68", page) == "Heat must reach 68\u00b0"
    assert document_words("Then 68", page) == "Then 68\u00b0"


def test_document_words_returns_the_quote_as_given_when_only_whitespace_differs():
    page = "Theownermustreturnthedeposit within14days after the move."
    quote = "The owner must return the deposit within 14 days"
    assert document_words(quote, page) == quote


def test_document_words_makes_a_line_break_inside_the_passage_one_space():
    page = "The owner must return\nthe deposit\n  within 14 days after the tenant moves out."
    assert document_words("the owner must return the deposit within 14 days", page) == "The owner must return the deposit within 14 days"


def test_document_words_returns_the_quote_when_the_page_does_not_hold_it():
    assert document_words("Words found nowhere on the page", LATE_PAGE) == "Words found nowhere on the page"


def test_a_citation_carries_the_documents_own_characters_but_the_saved_quotes_are_untouched(pages, fake_sources):
    quote = "the owner must return the deposit within 14 days after the tenant moves out"
    result = answer_question("deposit?", hits_for(pages), FakeClient([reply(citations=[{"passage": "P2", "quote": quote}])]), fake_sources)
    assert result["citations"][0]["quote"] == "The owner must return the deposit within 14 days after the tenant moves out"
    assert result["quotes"] == [quote]


def test_document_words_takes_whole_words():
    assert document_words("caf", "The caf\u00e9 opens at nine.") == "caf\u00e9"
    assert document_words("1", "Add 1\u00bd cups of rice.") == "1\u00bd"
    assert document_words("5 percent", "Rent rose 25 percent last year.") == "5 percent"
    assert document_words("is 2.5", "Rent rose to 2.5 percent. It is 2.5 now.") == "is 2.5"


def test_document_words_gives_back_the_quote_when_it_would_cut_a_number():
    assert document_words("5 days", "Notice within 15 days of the move.") == "5 days"
    assert document_words("1", "The deposit is $1,500 at most.") == "1"
    assert document_words("2", "Rent rose 2.5 percent last year.") == "2"
    assert document_words("5 percent", "Rent rose 2.5 percent last year.") == "5 percent"
    assert document_words("5,000", "It costs 5,000.00 in all.") == "5,000"


def test_document_words_does_not_cross_a_comma_or_period_that_ends_a_sentence():
    assert document_words("is 5", "The fee is 5, then more.") == "is 5"
    assert document_words("is 5", "The fee is 5. Then more.") == "is 5."


def test_document_words_closes_a_bracket_or_quote_it_opened():
    assert document_words("the form (RTP-8", "File the form (RTP-8) with the clerk.") == "the form (RTP-8)"
    assert document_words("the form (RTP-8) with", "File the form (RTP-8) with the clerk.") == "the form (RTP-8) with"
    assert document_words("RTP-8", "File the form (RTP-8) with the clerk.") == "RTP-8"
    assert document_words("the term held in trust", "Use the term \u201cheld in trust\u201d by the owner.") == "the term \u201cheld in trust\u201d"
    assert document_words("see the list", "Pay now [see the list] or later.") == "see the list"
    assert document_words("a list [see the list", "Pay a list [see the list] or later.") == "a list [see the list]"


def test_document_words_takes_a_period_and_a_closer_in_the_pages_order():
    assert document_words("Pay (see the rule", "Pay (see the rule.) Then wait.") == "Pay (see the rule.)"
    assert document_words("see the rule", "Pay (see the rule.) Then wait.") == "see the rule."
    assert document_words("said yes", "He said \u201cyes.\u201d Then left.") == "said \u201cyes.\u201d"
    assert document_words("said yes", "He said \u201cyes\u201d. Then left.") == "said \u201cyes\u201d."
    assert document_words("said yes", "He said \u201cyes\u201d.. Then left.") == "said \u201cyes\u201d."


def test_document_words_does_not_shift_after_a_character_that_changes_length_in_lower_case():
    page = "\u0130stanbul office. The owner must return the deposit, unless agreed."
    assert document_words("The owner must return the deposit", page) == "The owner must return the deposit"
    assert document_words("istanbul office", page) == "\u0130stanbul office."
    many = "\u0130" * 30 + " The rent is due."
    assert document_words("The rent is due", many) == "The rent is due."


def test_document_words_uses_the_quotes_spacing_where_the_page_has_only_whitespace_or_nothing():
    assert document_words("residential tenants rights guide", "Residential T enants Rights Guide here") == "Residential Tenants Rights Guide"
    assert document_words("residential tenants' rights guide", "The Residential T enants\u2019 Rights Guide here") == "Residential Tenants\u2019 Rights Guide"
    assert document_words("the owner must", "Theownermust return") == "The owner must"
    assert document_words("the owner must", "The  owner\n must return") == "The owner must"


def test_document_words_uses_the_pages_characters_where_the_page_has_punctuation():
    assert document_words("end next", "The end. Next step.") == "end. Next"
    assert document_words("end next", "The end Next step.") == "end Next"


def test_document_words_never_raises_for_an_empty_or_missing_quote():
    assert document_words("", LATE_PAGE) == ""
    assert document_words("!!!", LATE_PAGE) == "!!!"


TWO_NOTICES = "The owner must give 15 days written notice in winter. In summer the owner must give 5 days written notice instead."
TWO_NOTICES_BACKWARDS = "In summer the owner must give 5 days written notice instead. The owner must give 15 days written notice in winter."


def test_a_quote_may_not_start_inside_a_number():
    assert find_quote("5 days", "Notice within 15 days of the move.") is None
    assert find_quote("500 dollars", "The deposit is 1,500 dollars at most.") is None
    assert find_quote("5 days", "Notice within 1.5 days of the move.") is None


def test_a_quote_may_not_end_inside_a_number():
    assert find_quote("within 1", "Notice within 15 days of the move.") is None
    assert find_quote("a deposit of 1", "Pay a deposit of 1,500 dollars.") is None
    assert find_quote("is 2", "Rent rose 2.5 percent.") is None


def test_a_quote_may_end_before_a_comma_or_period_that_is_not_in_a_number():
    assert find_quote("is 5", "The fee is 5, then more.") is not None
    assert find_quote("is 5", "The fee is 5. Then more.") is not None


def test_the_finder_takes_the_first_match_that_does_not_cut_a_number():
    for page, quote, start in [(TWO_NOTICES, "5 days written notice", TWO_NOTICES.rindex("5 days")),
                               (TWO_NOTICES, "15 days written notice", TWO_NOTICES.index("15 days")),
                               (TWO_NOTICES_BACKWARDS, "5 days written notice", TWO_NOTICES_BACKWARDS.index("5 days")),
                               (TWO_NOTICES_BACKWARDS, "15 days written notice", TWO_NOTICES_BACKWARDS.rindex("15 days"))]:
        found = find_quote(quote, page)
        assert found is not None and found[0] == start
        assert document_words(quote, page).startswith(quote.split()[0] + " days")
        assert page[start:start + len(quote)] == document_words(quote, page)


def test_a_cut_number_is_refused_by_the_citation_check(pages):
    page = [{"doc": "guide-a", "page": 1, "text": "The owner must give 15 days written notice before entering."}]
    hits = build_chunks(page, 0)
    cut = reply(citations=[{"passage": "P1", "quote": "The owner must give 5 days written notice"}])
    whole = reply(citations=[{"passage": "P1", "quote": "The owner must give 15 days written notice"}])
    assert not check_citations(json.loads(cut), hits)
    assert check_citations(json.loads(whole), hits)


def test_a_cut_word_is_still_allowed_and_printed_whole():
    page = "File the notice on form (Form DBB-NO) with the board."
    assert find_quote("form (Form DBB-N)", page) is not None
    assert document_words("the notice on form (Form DBB-N)", page) == "the notice on form (Form DBB-NO)"
    assert document_words("(Form DBB-N)", page) == "Form DBB-NO"


def test_every_saved_quote_passes_the_number_rule():
    if not PAGES_FILE.exists():
        pytest.skip("the downloaded documents are not here")
    pages = {(page["doc"], page["page"]): page["text"] for page in load_pages()}
    checked = 0
    for row in load_results()["answers"]:
        for quote in row.get("quotes", []):
            assert any(find_quote(quote, pages[(item["doc"], item["page"])]) for item in row["cited"]), quote
            checked += 1
    assert checked == 409
