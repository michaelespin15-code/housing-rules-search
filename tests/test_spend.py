from pathlib import Path

import pytest

from housing_search.spend import Ledger, SpendCeiling, dollars_for


def test_dollars_for_chat_model():
    assert dollars_for("gpt-4o-mini", 1_000_000, 1_000_000) == pytest.approx(0.75)


def test_ledger_persists_across_restarts(tmp_path):
    path = tmp_path / "spend.json"
    Ledger(path).record("gpt-4o-mini", 1_000_000, 0)
    assert Ledger(path).spent == pytest.approx(0.15)


def test_ledger_refuses_a_call_that_could_pass_the_ceiling(tmp_path):
    ledger = Ledger(tmp_path / "s.json", ceiling=0.01)
    ledger.record("gpt-4o-mini", 60_000, 0)
    with pytest.raises(SpendCeiling):
        ledger.allow("gpt-4o-mini", 30_000, 350)


def test_ledger_allows_a_small_call_under_the_ceiling(tmp_path):
    Ledger(tmp_path / "s.json", ceiling=0.50).allow("gpt-4o-mini", 9000, 350)


def test_a_record_leaves_only_the_finished_file_beside_nothing_else(tmp_path):
    path = tmp_path / "spend.json"
    Ledger(path).record("gpt-4o-mini", 1_000_000, 0)
    assert [item.name for item in tmp_path.iterdir()] == ["spend.json"]


def test_a_write_that_dies_halfway_leaves_the_last_whole_ledger(tmp_path, monkeypatch):
    path = tmp_path / "spend.json"
    ledger = Ledger(path)
    ledger.record("gpt-4o-mini", 1_000_000, 0)
    real_write = Path.write_text

    def dies_halfway(self, text, *args, **kwargs):
        real_write(self, text[: len(text) // 2], *args, **kwargs)
        raise OSError("disk went away")

    monkeypatch.setattr(Path, "write_text", dies_halfway)
    with pytest.raises(OSError):
        ledger.record("gpt-4o-mini", 1_000_000, 0)
    monkeypatch.undo()
    assert Ledger(path).spent == pytest.approx(0.15)
