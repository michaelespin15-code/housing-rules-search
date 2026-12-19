from pathlib import Path

from housing_search.evalrun import load_results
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
    assert len(README.splitlines()) < 90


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
