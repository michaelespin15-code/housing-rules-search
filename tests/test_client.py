import json

import pytest

from housing_search import openai_client
from housing_search.openai_client import ApiError, OpenAIClient
from housing_search.spend import Ledger, SpendCeiling


def test_client_refuses_before_any_network_call_at_the_ceiling(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(openai_client, "post_json", lambda *a, **k: called.append(1))
    client = OpenAIClient(Ledger(tmp_path / "s.json", ceiling=0.0), key="test-key")
    with pytest.raises(SpendCeiling):
        client.chat([{"role": "user", "content": "hello"}])
    assert called == []


def test_client_records_the_cost_the_service_reports(tmp_path, monkeypatch):
    reply = {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}
    monkeypatch.setattr(openai_client, "post_json", lambda *a, **k: reply)
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key")
    client.chat([{"role": "user", "content": "hello"}])
    assert client.ledger.spent == pytest.approx(0.00015 + 0.00006)


def test_missing_key_is_a_plain_error(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ApiError):
        openai_client.api_key_from_environment()


def test_embeddings_are_batched_and_counted(tmp_path, monkeypatch):
    sizes = []

    def fake_post(path, body, key, **options):
        sizes.append(len(body["input"]))
        return {"data": [{"embedding": [0.0]} for _ in body["input"]], "usage": {"prompt_tokens": 10}}

    monkeypatch.setattr(openai_client, "post_json", fake_post)
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key")
    assert len(client.embed(["x"] * 130)) == 130 and sizes == [64, 64, 2]


def test_client_uses_given_timeout_and_attempts(tmp_path, monkeypatch):
    seen = []

    def fake_post(path, body, key, **options):
        seen.append(options)
        return {"data": [{"embedding": [0.0]}], "usage": {"prompt_tokens": 1}}

    monkeypatch.setattr(openai_client, "post_json", fake_post)
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key", timeout=12, attempts=2)
    client.embed(["x"])
    assert seen == [{"timeout": 12, "attempts": 2, "deadline": None}]


@pytest.mark.parametrize("call", ["embed", "chat"])
def test_request_timeout_and_retry_count_reach_the_network_call(tmp_path, monkeypatch, call):
    seen = []

    def fake_urlopen(request, timeout):
        seen.append(timeout)
        raise TimeoutError()

    monkeypatch.setattr(openai_client.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(openai_client.time, "sleep", lambda seconds: None)
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key", timeout=6, attempts=2)
    with pytest.raises(ApiError):
        client.embed(["x"]) if call == "embed" else client.chat([{"role": "user", "content": "hello"}])
    assert seen == [6, 6]


class Clock:
    """A clock the fake network and fake sleep move forward."""

    def __init__(self):
        self.now = 100.0
        self.timeouts = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def urlopen(self, request, timeout):
        self.timeouts.append(timeout)
        self.now += timeout
        raise TimeoutError()


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(openai_client, "time", fake)
    monkeypatch.setattr(openai_client.urllib.request, "urlopen", fake.urlopen)
    return fake


def ask_model(client, call):
    if call == "embed":
        return client.embed(["x"])
    return client.chat([{"role": "user", "content": "hello"}])


@pytest.mark.parametrize("call", ["embed", "chat"])
def test_an_attempt_is_cut_to_the_time_left(tmp_path, clock, call):
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key", timeout=6, attempts=1, deadline=103.5)
    with pytest.raises(ApiError):
        ask_model(client, call)
    assert clock.timeouts == [3.5]


@pytest.mark.parametrize("call", ["embed", "chat"])
def test_no_request_is_sent_when_under_a_second_is_left(tmp_path, clock, call):
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key", timeout=6, attempts=2, deadline=100.5)
    with pytest.raises(ApiError):
        ask_model(client, call)
    assert clock.timeouts == []


@pytest.mark.parametrize("call", ["embed", "chat"])
def test_no_retry_is_sent_when_the_first_attempt_used_the_time(tmp_path, clock, call):
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key", timeout=6, attempts=2, deadline=107.5)
    with pytest.raises(ApiError):
        ask_model(client, call)
    assert clock.timeouts == [6]


@pytest.mark.parametrize("call", ["embed", "chat"])
def test_with_no_deadline_both_attempts_use_the_full_timeout(tmp_path, clock, call):
    client = OpenAIClient(Ledger(tmp_path / "s.json"), key="test-key", timeout=6, attempts=2)
    with pytest.raises(ApiError):
        ask_model(client, call)
    assert clock.timeouts == [6, 6]
