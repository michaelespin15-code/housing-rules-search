from pathlib import Path

from housing_search.evalrun import load_results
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
