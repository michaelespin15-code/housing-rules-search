import inspect
from pathlib import Path

from housing_search.evalrun import load_results
from housing_search.limits import KEEP_SECONDS, take
from housing_search.web import MAX_QUESTION_CHARS
from housing_search.questions import load_questions
from housing_search.report import results_table

README = (Path(__file__).parent.parent / "README.md").read_text()


def test_readme_contains_the_results_table_exactly():
    assert results_table(load_results()) in README


def test_readme_spend_matches_the_ledger_in_the_results_file():
    spent = load_results()["meta"]["spent_usd_total_ledger"]
    assert f"${spent:.2f} of a $0.50 ceiling" in README


def test_readme_names_the_run_settings_used():
    meta = load_results()["meta"]
    assert f"{meta['runs']} runs" in README and meta["model"] in README and f"temperature {meta['temperature']}" in README


def test_readme_says_when_keyword_ties_and_is_short():
    assert "keyword ties" in README.lower()
    assert len(README.splitlines()) < 110


def test_readme_has_the_legal_sentence_and_no_em_dash_or_local_path():
    assert "Not legal advice" in README
    assert "\u2014" not in README and "/root" not in README


def test_readme_counts_of_wrong_refusals_match_the_saved_answers():
    expected = {question["id"]: question["expected"] for question in load_questions()}
    refused = [a["refused_by"] for a in load_results()["answers"] if not a["answered"] and expected[a["id"]] != ["refuse"]]
    assert f"{refused.count('code check')} of the {len(refused)} wrong refusals came from the code" in README
    assert f"and {refused.count('model')} from the model" in README


def test_readme_count_of_the_wrong_bedbug_form_matches_the_saved_answers():
    answers = [a["answer"] for a in load_results()["answers"] if a["id"] == "two_docs-05" and a["answered"]]
    wrong = [text for text in answers if "DBB-N" in text and "DBB-NO" not in text]
    assert f"{len(wrong)} of {len(answers)} answers sent the tenant to form DBB-N" in README


def web_results():
    return load_results("web.json")


def test_readme_reports_the_web_handler_run_from_the_saved_file():
    saved = web_results()
    test = saved["summary"]["test"]
    assert saved["meta"]["questions"] == 47 and saved["meta"]["through"] == "web.handler"
    assert f"{test['cites_expected']['rate'] * 100:.0f}% of answers cite an expected page" in README
    assert f"against {test['cites_expected']['saved_high'] * 100:.0f}% in the saved vector runs" in README
    assert f"Correct refusals stayed at {test['correct_refusal']['rate'] * 100:.0f}%" in README
    assert "on my machine and not on AWS (`evals/results/web.json`)" in README


def test_readme_names_the_one_question_the_web_run_refused():
    expected = {question["id"]: question["expected"] for question in load_questions()}
    refused = [a["id"] for a in web_results()["answers"] if not a["answered"] and expected[a["id"]] != ["refuse"]]
    assert refused == ["two_docs-05"]
    saved = [a["answered"] for a in load_results()["answers"] if a["id"] == "two_docs-05"]
    assert len(saved) == 9 and all(saved)
    assert "the bedbug question, answered in all 9 saved runs, was refused" in README


def test_readme_says_the_web_run_was_not_rechecked_and_all_saved_quotes_pass_the_number_rule():
    quotes = sum(len(a.get("quotes", [])) for a in load_results()["answers"])
    assert "keeps no quotes, so it was not re-checked" in README
    assert f"all {quotes} quotes in the saved runs pass the rule" in README
    assert "a quote may not cut a number" in README.lower()


def test_readme_says_the_package_tests_download_two_wheels_and_the_page_is_not_online():
    assert "the package tests download two wheels" in README
    assert "no web interface" not in README
    assert "The page is in `web/` and is not online yet" in README


def test_readme_limits_match_the_code_and_the_counter_table():
    assert f"{MAX_QUESTION_CHARS} characters a question" in README
    defaults = inspect.signature(take).parameters
    assert f"{defaults['per_visitor'].default} questions a day per connection" in README
    assert f"{defaults['per_day'].default} a day in total" in README
    assert "refuses when the counter cannot be read" in README
    assert KEEP_SECONDS == 2 * 24 * 60 * 60 and "for about two days" in README
    assert "questions are not stored" in README
