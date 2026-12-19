import json
from pathlib import Path

import pytest

from housing_search import NOT_LEGAL_ADVICE
from housing_search.answer import REFUSAL, squash
from housing_search.evalrun import load_results
from housing_search.examples import EXAMPLE_IDS, build_examples
from housing_search.ingest import load_pages
from housing_search.paths import PAGES_FILE
from housing_search.questions import load_questions
from housing_search.sources import load_sources
from tests.conftest import FAKE_SOURCES

LATE_QUOTE = "A late fee may not be more than $50 or 5% of the rent."
DEPOSIT_QUOTE = "A deposit may not be more than one month's rent."
RETURN_QUOTE = "The owner must return the deposit within 14 days."
PAGES = [
    {"doc": "guide-a", "page": 3, "text": "Rent is due on the first. A late fee may not be more than $50 or 5% of the rent. Other pages say more."},
    {"doc": "guide-a", "page": 4, "text": "Unrelated words about pets."},
    {"doc": "guide-b", "page": 7, "text": "A deposit may not be more than one month's rent. The owner must return the deposit within 14 days."},
    {"doc": "guide-b", "page": 8, "text": "The same late fee words appear here too: A late fee may not be more than $50 or 5% of the rent."},
]
QUESTIONS = [{"id": name, "question": f"Question for {name}?"} for name in EXAMPLE_IDS]
SOURCE_LIST = list(FAKE_SOURCES.values())


def saved_answer(name, cited, quotes, answered=True, method="vector", run=1):
    row = {"run": run, "method": method, "id": name, "answered": answered, "cited": cited, "quotes": quotes}
    if answered:
        row["answer"] = f"Answer for {name}."
    return row


def results_with(extra=()):
    rows = [
        saved_answer("tenant-06", [{"doc": "guide-a", "page": 3}], [LATE_QUOTE]),
        saved_answer("tenant-10", [{"doc": "guide-a", "page": 3}], [LATE_QUOTE]),
        saved_answer("tenant-02", [{"doc": "guide-b", "page": 7}], [DEPOSIT_QUOTE, RETURN_QUOTE]),
        saved_answer("unanswerable-05", [], [], answered=False),
    ]
    return {"answers": rows + list(extra)}


def build(results=None):
    return build_examples(results or results_with(), QUESTIONS, PAGES, SOURCE_LIST)


def by_id(built):
    return {example["id"]: example for example in built["examples"]}


def test_the_four_examples_come_in_the_agreed_order():
    assert [example["id"] for example in build()["examples"]] == ["tenant-06", "tenant-10", "tenant-02", "unanswerable-05"]


def test_each_example_is_marked_saved_and_carries_its_question():
    for example in build()["examples"]:
        assert example["saved"] is True
        assert example["question"] == f"Question for {example['id']}?"


def test_an_answered_example_has_the_answer_notice_and_one_source_per_quote():
    deposit = by_id(build())["tenant-02"]
    assert deposit["status"] == "answered"
    assert deposit["answer"] == "Answer for tenant-02."
    assert deposit["notice"] == NOT_LEGAL_ADVICE
    assert [source["quote"] for source in deposit["sources"]] == [DEPOSIT_QUOTE, RETURN_QUOTE]
    assert {source["url"] for source in deposit["sources"]} == {"https://example.test/b.pdf#page=7"}


def test_a_source_names_the_document_edition_and_page():
    late = by_id(build())["tenant-06"]["sources"][0]
    assert late == {"title": "Guide A", "publisher": "Test Agency", "edition": "2020", "page": 3,
                    "url": "https://example.test/a.pdf#page=3", "quote": LATE_QUOTE}


def test_a_quote_is_paired_with_the_cited_page_not_another_page_that_holds_it():
    late = by_id(build())["tenant-06"]["sources"][0]
    assert late["page"] == 3


def test_a_refusal_has_the_refusal_sentence_and_no_sources():
    refused = by_id(build())["unanswerable-05"]
    assert refused["status"] == "refused"
    assert refused["message"] == REFUSAL
    assert "sources" not in refused


def test_the_document_list_comes_from_the_sources():
    assert build()["documents"] == [
        {"title": "Guide A", "edition": "2020", "url": "https://example.test/a.pdf"},
        {"title": "Guide B", "edition": "2021", "url": "https://example.test/b.pdf"},
    ]


def test_only_vector_run_one_is_used():
    other = saved_answer("tenant-06", [{"doc": "guide-a", "page": 4}], ["Unrelated words about pets."], method="keyword")
    later = saved_answer("tenant-06", [{"doc": "guide-a", "page": 4}], ["Unrelated words about pets."], run=2)
    built = build(results_with([other, later]))
    assert by_id(built)["tenant-06"]["sources"][0]["quote"] == LATE_QUOTE


def test_a_quote_found_on_no_cited_page_fails_loudly():
    results = results_with()
    results["answers"][0]["quotes"] = ["Words that no page holds anywhere."]
    with pytest.raises(ValueError, match="tenant-06"):
        build(results)


def test_a_quote_found_only_on_an_uncited_page_fails_loudly():
    results = results_with()
    results["answers"][0]["cited"] = [{"doc": "guide-a", "page": 4}]
    with pytest.raises(ValueError, match="tenant-06"):
        build(results)


def test_a_missing_example_fails_loudly():
    results = results_with()
    results["answers"] = results["answers"][1:]
    with pytest.raises(ValueError, match="tenant-06"):
        build(results)


def test_a_quote_is_shown_in_the_documents_own_characters():
    results = results_with()
    results["answers"][0]["quotes"] = ["a late fee may not be more than 50 or 5 of the rent"]
    quote = build(results)["examples"][0]["sources"][0]["quote"]
    assert quote == "A late fee may not be more than $50 or 5% of the rent."


def test_a_quote_matches_a_page_that_differs_only_in_spacing_and_marks():
    results = results_with()
    results["answers"][0]["quotes"] = ["a late fee may not be more than 50 or 5 of the rent"]
    assert build(results)["examples"][0]["sources"][0]["page"] == 3


def test_the_committed_file_holds_the_saved_runs_quotes_in_the_same_letters_and_digits():
    committed = json.loads((Path(__file__).parent.parent / "web" / "src" / "examples.json").read_text())
    saved = {row["id"]: row for row in load_results()["answers"] if row["run"] == 1 and row["method"] == "vector"}
    assert [example["id"] for example in committed["examples"]] == list(EXAMPLE_IDS)
    for example in committed["examples"]:
        row = saved[example["id"]]
        assert example["saved"] is True
        assert [squash(source["quote"]) for source in example.get("sources", [])] == [squash(quote) for quote in row.get("quotes", [])]
        assert example.get("answer") == row.get("answer")
        assert {source["page"] for source in example.get("sources", [])} <= {citation["page"] for citation in row["cited"]}


def test_the_committed_document_list_has_every_source():
    committed = json.loads((Path(__file__).parent.parent / "web" / "src" / "examples.json").read_text())
    assert [doc["url"] for doc in committed["documents"]] == [source["url"] for source in load_sources()]


def test_rebuilding_the_committed_file_from_the_saved_results_changes_nothing():
    if not PAGES_FILE.exists():
        pytest.skip("the downloaded documents are not here")
    committed = (Path(__file__).parent.parent / "web" / "src" / "examples.json").read_text()
    built = build_examples(load_results(), load_questions(), load_pages(), load_sources())
    assert json.dumps(built, indent=2, ensure_ascii=False) + "\n" == committed
