import base64
import json
import types

import boto3
import pytest
from moto import mock_aws

from housing_search import web
from housing_search.openai_client import ApiError
from housing_search.service import ask as real_ask
from housing_search.sources import load_sources
from housing_search.spend import SpendCeiling
from tests.conftest import FakeClient

QUESTION = "Can my landlord keep my whole security deposit?"
ADDRESS = "203.0.113.7:51234"
ANSWERED = {"status": "answered", "answer": "Yes.", "sources": [], "notice": "x"}


class StubIndex:
    def search(self, question, method, k=5, query_vector=None):
        return [{"doc": load_sources()[0]["id"], "page": 1, "text": "The owner must return the deposit within 14 days."}]


class CountingTable:
    def __init__(self):
        self.calls = 0

    def update_item(self, **options):
        self.calls += 1
        return {}


class Setup:
    def __init__(self, tmp_path):
        self.client = FakeClient(tmp_path=tmp_path)
        self.taken = []
        self.asked = []
        self.outcome = None


@pytest.fixture
def setup(monkeypatch, tmp_path):
    state = Setup(tmp_path)
    resources = types.SimpleNamespace(index=StubIndex(), salt="salt", key="key", table=CountingTable())
    monkeypatch.setattr(web, "cached", {})
    monkeypatch.setattr(web, "build_resources", lambda: resources)
    monkeypatch.setattr(web, "make_client", lambda key, now: state.client)
    monkeypatch.setenv("DAILY_LIMIT", "200")

    def fake_take(table, visitor, now, salt, **options):
        state.taken.append(visitor)
        return state.outcome

    def fake_ask(question, index, client, sources=None):
        state.asked.append(question)
        return ANSWERED

    monkeypatch.setattr(web.limits, "take", fake_take)
    monkeypatch.setattr(web.service, "ask", fake_ask)
    state.resources = resources
    return state


def event(body=None, address=ADDRESS, method="POST", path="/api/ask", encoded=False, question=QUESTION):
    if body is None:
        body = json.dumps({"question": question})
    if encoded:
        body = base64.b64encode(body.encode()).decode()
    headers = {"content-type": "application/json"}
    if address is not None:
        headers["cloudfront-viewer-address"] = address
    return {"version": "2.0", "rawPath": path, "headers": headers, "body": body, "isBase64Encoded": encoded,
            "requestContext": {"http": {"method": method, "path": path}}}


def call(item):
    response = web.handler(item, None)
    return response["statusCode"], json.loads(response["body"]), response


def test_a_good_question_returns_the_service_answer(setup):
    status, body, response = call(event())
    assert status == 200 and body == ANSWERED
    assert response["headers"]["cache-control"] == "no-store"
    assert response["headers"]["content-type"] == "application/json"
    assert setup.taken == ["203.0.113.7"] and setup.asked == [QUESTION]


def test_a_base64_body_is_decoded(setup):
    status, _, _ = call(event(encoded=True))
    assert status == 200 and setup.asked == [QUESTION]


def test_the_question_is_trimmed(setup):
    call(event(question="  " + QUESTION + "  \n"))
    assert setup.asked == [QUESTION]


def test_exactly_300_characters_is_allowed(setup):
    status, _, _ = call(event(question="a" * 300))
    assert status == 200


BAD_INPUTS = {
    "empty": event(question=""),
    "only spaces": event(question="   \n\t "),
    "301 characters": event(question="a" * 301),
    "301 after the spaces are trimmed": event(question=" " + "a" * 301),
    "not json": event(body="not json at all"),
    "json but not an object": event(body="[1, 2]"),
    "no question": event(body='{"other": 1}'),
    "question is a number": event(body='{"question": 5}'),
    "question is a list": event(body='{"question": ["a"]}'),
    "no body": {**event(), "body": None},
    "base64 that is not text": {**event(body="//79/g=="), "isBase64Encoded": True},
    "base64 that is not base64": {**event(body="!!!"), "isBase64Encoded": True},
    "body far too large": event(body=json.dumps({"question": "a" * 100000})),
}


@pytest.mark.parametrize("name", BAD_INPUTS)
def test_odd_input_is_a_400_with_no_count_and_no_model_call(setup, name):
    status, body, _ = call(BAD_INPUTS[name])
    assert (status, body) == (400, {"status": "error", "code": "bad_question"})
    assert setup.taken == [] and setup.asked == [] and setup.client.chat_calls == 0
    assert setup.resources.table.calls == 0


@pytest.mark.parametrize("item", [event(method="GET"), event(path="/other"), event(method="PUT", path="/"), {}])
def test_other_path_or_method_is_404(setup, item):
    status, body, _ = call(item)
    assert status == 404 and setup.taken == [] and setup.asked == []


@pytest.mark.parametrize("scope", ["visitor", "day"])
def test_a_refused_count_is_429_with_its_scope(setup, scope):
    setup.outcome = scope
    status, body, _ = call(event())
    assert (status, body) == (429, {"status": "limited", "scope": scope})
    assert setup.asked == []


def test_missing_visitor_address_is_503_before_any_count(setup):
    status, body, _ = call(event(address=None))
    assert (status, body) == (503, {"status": "error", "code": "unavailable"})
    assert setup.taken == [] and setup.asked == []


@pytest.mark.parametrize("address, expected", [
    ("203.0.113.7:51234", "203.0.113.7"),
    ("2001:db8:85a3::8a2e:370:7334:51234", "2001:db8:85a3::8a2e:370:7334"),
    ("[2001:db8::1]:51234", "2001:db8::1"),
    ("203.0.113.7", "203.0.113.7"),
])
def test_the_port_is_dropped_from_the_visitor_address(setup, address, expected):
    call(event(address=address))
    assert setup.taken == [expected]


@pytest.mark.parametrize("address", ["", "  ", ":5"])
def test_an_empty_visitor_address_is_503(setup, address):
    status, _, _ = call(event(address=address))
    assert status == 503 and setup.taken == []


def test_a_counter_failure_is_503_with_no_model_call(setup, monkeypatch):
    def broken(*args, **options):
        raise RuntimeError("table unreachable")

    monkeypatch.setattr(web.limits, "take", broken)
    status, body, _ = call(event())
    assert (status, body) == (503, {"status": "error", "code": "unavailable"})
    assert setup.asked == [] and setup.client.chat_calls == 0


@pytest.mark.parametrize("failure", [ApiError("HTTP 500 from /embeddings"), SpendCeiling("over"), ValueError("x")])
def test_a_model_failure_is_503(setup, monkeypatch, failure):
    def broken(*args, **options):
        raise failure

    monkeypatch.setattr(web.service, "ask", broken)
    status, body, _ = call(event())
    assert (status, body) == (503, {"status": "error", "code": "unavailable"})


def test_a_malformed_model_reply_is_503(setup, monkeypatch):
    setup.client.replies = [json.dumps({"supported": True, "answer": "x", "citations": 5})]
    monkeypatch.setattr(web.service, "ask", real_ask)
    status, body, _ = call(event())
    assert (status, body) == (503, {"status": "error", "code": "unavailable"})
    assert setup.client.chat_calls == 1


@pytest.mark.parametrize("value", [None, "", "abc", "-1", "1.5", " 5", "five", "²"])
def test_a_bad_daily_limit_is_503_never_no_limit(setup, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("DAILY_LIMIT")
    else:
        monkeypatch.setenv("DAILY_LIMIT", value)
    status, _, _ = call(event())
    assert status == 503 and setup.taken == [] and setup.asked == []


def test_a_daily_limit_of_zero_refuses_the_first_question(monkeypatch, tmp_path):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        table = boto3.resource("dynamodb").create_table(
            TableName="limits", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}])
        client = FakeClient(tmp_path=tmp_path)
        resources = types.SimpleNamespace(index=StubIndex(), salt="salt", key="key", table=table)
        monkeypatch.setattr(web, "cached", {})
        monkeypatch.setattr(web, "build_resources", lambda: resources)
        monkeypatch.setattr(web, "make_client", lambda key, now: client)
        monkeypatch.setenv("DAILY_LIMIT", "0")
        status, body, _ = call(event())
        assert (status, body) == (429, {"status": "limited", "scope": "day"})
        assert client.chat_calls == 0


def test_a_failed_load_answers_503_and_the_next_request_tries_again(setup, monkeypatch):
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("parameter store down")
        return setup.resources

    monkeypatch.setattr(web, "build_resources", flaky)
    assert call(event())[0] == 503 and setup.taken == []
    assert call(event())[0] == 200
    assert call(event())[0] == 200 and len(attempts) == 2


def test_the_log_has_no_question_text(setup, monkeypatch, capsys, caplog):
    secret_question = "my landlord Zorblax Quimby locked me out"
    call(event(question=secret_question))
    monkeypatch.setattr(web.service, "ask", lambda *a, **k: (_ for _ in ()).throw(ApiError(secret_question)))
    call(event(question=secret_question))
    call(event(question=secret_question + " " + "a" * 300))
    captured = capsys.readouterr()
    assert "Zorblax" not in captured.out + captured.err + caplog.text
    lines = [json.loads(line) for line in captured.out.splitlines() if line.strip()]
    assert [line["status"] for line in lines] == [200, 503, 400]
    assert all(set(line) >= {"status", "seconds", "refused_by"} for line in lines)


def test_the_log_names_who_refused_and_the_error_class_only(setup, monkeypatch, capsys):
    setup.outcome = "day"
    call(event())
    setup.outcome = None
    monkeypatch.setattr(web.service, "ask", lambda *a, **k: (_ for _ in ()).throw(ApiError("secret detail")))
    call(event())
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines()]
    assert lines[0]["refused_by"] == "day" and lines[1]["error"] == "ApiError"
    assert "secret detail" not in out
