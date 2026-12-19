from housing_search.evalrun import covers_groups, has_key_phrase, judge, rate_over_runs, summarize_method
from housing_search.search import METHODS

ANSWERABLE = {"id": "q1", "split": "dev", "expected": ["d:1", "e:2"], "answer_contains": ["x"]}
REFUSAL_Q = {"id": "q2", "split": "dev", "expected": ["refuse"], "answer_contains": None}


def record(**fields):
    base = {"run": 1, "method": "keyword", "id": "q1", "status": "ok", "answered": True,
            "cited": [{"doc": "d", "page": 1}, {"doc": "e", "page": 2}], "has_key_phrase": True, "seconds": 1.0, "dollars": 0.001}
    return {**base, **fields}


def test_every_group_must_be_covered():
    assert covers_groups(ANSWERABLE, {("d", 1), ("e", 2)})
    assert not covers_groups(ANSWERABLE, {("d", 1)})


def test_good_answer_passes_every_flag():
    flags = judge(ANSWERABLE, record())
    assert flags["cites_expected"] and flags["key_phrase"] and not flags["wrong_refusal"]


def test_a_crash_fails_every_rate():
    for crashed in (None, record(status="error:ApiError"), record(status="ceiling")):
        flags = judge(ANSWERABLE, crashed)
        assert not flags["cites_expected"] and not flags["key_phrase"] and flags["wrong_refusal"] and flags["unfinished"]
        assert not judge(REFUSAL_Q, crashed)["correct_refusal"]


def test_refusal_is_correct_only_when_finished_and_not_answered():
    assert judge(REFUSAL_Q, record(id="q2", answered=False, cited=[]))["correct_refusal"]
    assert not judge(REFUSAL_Q, record(id="q2", answered=True))["correct_refusal"]


def test_rate_over_runs_reports_mean_and_spread():
    assert rate_over_runs([[True, True], [True, False], [False, False]]) == {"mean": 0.5, "low": 0.0, "high": 1.0}


def test_missing_runs_count_against_the_summary():
    retrieval = {"q1": {m: {"hit1": False, "hit5": True} for m in METHODS}}
    summary = summarize_method([ANSWERABLE, REFUSAL_Q], [record(run=1)], retrieval, "keyword", runs=3)
    assert summary["unfinished"] == 5
    assert summary["cites_expected"]["mean"] == round(1 / 3, 4)
    assert summary["correct_refusal"]["mean"] == 0.0
    assert summary["wrong_refusal"]["high"] == 1.0
    assert summary["hit5"] == 1 and summary["single_group"] == 0


def test_key_phrase_needs_one_match_unless_the_question_needs_all():
    question = {"answer_contains": ["150", "90"]}
    assert has_key_phrase(question, "at least 90 days before")
    assert not has_key_phrase({**question, "needs_all_phrases": True}, "at least 90 days before")
    assert has_key_phrase({**question, "needs_all_phrases": True}, "between 150 and 90 days before")
