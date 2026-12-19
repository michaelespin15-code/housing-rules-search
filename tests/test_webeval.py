import json
import types

import pytest
from botocore.exceptions import ClientError

from housing_search import evalrun, web, webeval
from housing_search.answer import check_citations, parse_reply
from housing_search.limits import take
from housing_search.sources import load_sources

DOC = load_sources()[0]["id"]
URL = load_sources()[0]["url"]
PAGE_TEXT = "The owner must return the security deposit within fourteen days after the tenant moves out."
SAVED = {"test": {"methods": {"vector": {
    "cites_expected": {"low": 0.9, "high": 0.9}, "key_phrase": {"low": 1.0, "high": 1.0},
    "correct_refusal": {"low": 1.0, "high": 1.0}, "wrong_refusal": {"low": 0.0, "high": 0.0}}}}}


class OnePageIndex:
    vectors = types.SimpleNamespace(shape=(1, 4))

    def search(self, question, method, k=5, query_vector=None):
        return [{"doc": DOC, "page": 3, "text": PAGE_TEXT}]


def reply(status, body):
    return {"statusCode": status, "headers": {}, "body": json.dumps(body)}


def answered_body(pages):
    return {"status": "answered", "answer": "Fourteen days.", "notice": "x",
            "sources": [{"url": f"{URL}#page={page}", "page": page, "quote": "q"} for page in pages]}


def question(name="single-01", expected=None, phrases=None):
    return {"id": name, "split": "test", "question": f"Question {name}?", "expected": expected or [f"{DOC}:3"],
            "answer_contains": phrases}


@pytest.fixture
def served(monkeypatch):
    resources = types.SimpleNamespace(index=OnePageIndex(), key="fake", salt="salt", table=webeval.MemoryCounter())
    monkeypatch.setattr(web, "cached", {"resources": resources})
    monkeypatch.setattr(web, "OpenAIClient", lambda **options: webeval.FakeModel(4))
    monkeypatch.setenv("DAILY_LIMIT", "200")
    return resources


def test_a_reply_is_judged_by_the_page_its_source_url_names():
    ids = webeval.id_by_url()
    record = webeval.record_for(question(phrases=["fourteen"]), reply(200, answered_body([3, 3])), 1.234, ids)
    assert record == {"id": "single-01", "status_code": 200, "status": "ok", "answered": True,
                      "cited": [{"doc": DOC, "page": 3}], "has_key_phrase": True, "seconds": 1.23}
    assert evalrun.judge(question(), record)["cites_expected"]


def test_a_refused_reply_is_a_finished_refusal():
    record = webeval.record_for(question(expected=["refuse"]), reply(200, {"status": "refused"}), 0.5, {})
    assert record["status"] == "ok" and not record["answered"]
    assert evalrun.judge(question(expected=["refuse"]), record) == {"correct_refusal": True}


@pytest.mark.parametrize("status", [429, 503, 400])
def test_a_reply_that_is_not_200_counts_as_a_failure_even_for_a_refusal_question(status):
    asked = question(expected=["refuse"])
    record = webeval.record_for(asked, reply(status, {"status": "error"}), 0.5, {})
    assert record["status"] == f"http:{status}" and record["status_code"] == status
    assert evalrun.judge(asked, record) == {"correct_refusal": False}


def test_each_question_comes_from_a_different_visitor_so_the_limit_of_20_never_stops_the_run(served):
    asked = [question(f"single-{number:02d}") for number in range(1, 26)]
    records = webeval.run_questions(asked, webeval.id_by_url())
    assert [record["status_code"] for record in records] == [200] * 25
    assert len({key for key in served.table.counts if key.startswith("visitor#")}) == 25


def test_the_memory_counter_refuses_the_21st_count_for_one_visitor():
    table = webeval.MemoryCounter()
    from datetime import datetime, timezone
    now = datetime(2026, 12, 19, 15, tzinfo=timezone.utc)
    outcomes = [take(table, "198.51.100.1", now, "salt") for _ in range(21)]
    assert outcomes[:20] == [None] * 20 and outcomes[20] == "visitor"


def test_the_fake_model_cites_words_that_are_on_the_page(served):
    hits = served.index.search("x", "vector")
    messages = [{"role": "user", "content": f"Passages:\n\n[P1] Title, page 3\n{hits[0]['text']}\n\nQuestion: x"}]
    data = parse_reply(webeval.FakeModel(4).chat(messages))
    assert check_citations(data, hits)


def test_the_run_stops_when_it_has_spent_more_than_its_budget(served):
    totals = iter([0.4035, 0.4100, 0.4400])
    with pytest.raises(webeval.OverBudget):
        webeval.run_questions([question(f"single-{n:02d}") for n in range(1, 4)], webeval.id_by_url(),
                              spent=lambda: next(totals))


def test_summary_sets_each_rate_beside_its_saved_range_and_flags_the_one_outside():
    asked = [question("single-01"), question("single-02"), question("unanswerable-01", expected=["refuse"])]
    ids = webeval.id_by_url()
    records = [webeval.record_for(asked[0], reply(200, answered_body([3])), 1, ids),
               webeval.record_for(asked[1], reply(200, {"status": "refused"}), 1, ids),
               webeval.record_for(asked[2], reply(200, {"status": "refused"}), 1, ids)]
    summary = webeval.summarize_web(asked, records, SAVED)["test"]
    assert summary["cites_expected"] == {"rate": 0.5, "saved_low": 0.9, "saved_high": 0.9, "inside": False}
    assert summary["correct_refusal"]["rate"] == 1.0 and summary["correct_refusal"]["inside"]
    assert summary["replies_not_200"] == 0


def test_a_rate_equal_to_the_saved_range_edge_counts_as_inside():
    assert webeval.inside(0.7368421, 0.7368, 0.7895)
    assert not webeval.inside(0.68, 0.7368, 0.7895)


def test_a_second_paid_run_is_refused_once_the_results_file_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(webeval, "RESULTS_DIR", tmp_path)
    webeval.refuse_second_paid_run()
    (tmp_path / "web.json").write_text("{}")
    with pytest.raises(SystemExit) as stopped:
        webeval.refuse_second_paid_run()
    assert str(stopped.value) == "web.json already exists; delete it to run again"
