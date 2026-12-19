import base64
import json
import logging
import time
import types
from datetime import datetime, timezone

import boto3
import numpy as np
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
UNAVAILABLE = {"status": "error", "code": "unavailable"}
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
        self.deadlines = []


@pytest.fixture
def setup(monkeypatch, tmp_path):
    state = Setup(tmp_path)
    resources = types.SimpleNamespace(index=StubIndex(), salt="salt", key="key", table=CountingTable())
    monkeypatch.setattr(web, "cached", {})
    monkeypatch.setattr(web, "build_resources", lambda: resources)
    monkeypatch.setattr(web, "make_client", lambda key, now, deadline: state.deadlines.append(deadline) or state.client)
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
    ("2001:db8:85a3::8a2e:370:7334:51234", "2001:db8:85a3::/64"),
    ("[2001:db8::1]:51234", "2001:db8::/64"),
    ("203.0.113.7", "203.0.113.7"),
])
def test_the_port_is_dropped_from_the_visitor_address(setup, address, expected):
    call(event(address=address))
    assert setup.taken == [expected]


@pytest.mark.parametrize("address", ["", "  ", ":5", "not an address:5", "1.2.3.4:1, 203.0.113.7:5", "203.0.113.999:5"])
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


def test_the_aws_clients_cannot_retry_past_two_attempts_or_wait_long():
    assert web.AWS_CONFIG.connect_timeout == 1 and web.AWS_CONFIG.read_timeout == 2
    assert web.AWS_CONFIG.retries == {"total_max_attempts": 2}


class Context:
    def __init__(self, milliseconds):
        self.milliseconds = milliseconds

    def get_remaining_time_in_millis(self):
        return self.milliseconds


def deadline_left(setup):
    return setup.deadlines[-1] - time.monotonic()


def test_without_a_context_the_deadline_is_28_seconds_out(setup):
    call(event())
    assert 27 < deadline_left(setup) <= 28


@pytest.mark.parametrize("milliseconds, low, high", [(100000, 27, 28), (20000, 17, 18)])
def test_the_deadline_is_the_smaller_of_30_seconds_and_the_time_left_minus_two(setup, milliseconds, low, high):
    web.handler(event(), Context(milliseconds))
    assert low < deadline_left(setup) <= high


def test_under_ten_seconds_left_is_503_with_no_count_and_no_model_call(setup):
    response = web.handler(event(), Context(11000))
    assert response["statusCode"] == 503 and json.loads(response["body"]) == UNAVAILABLE
    assert setup.taken == [] and setup.asked == [] and setup.client.chat_calls == 0


def test_ten_seconds_left_still_counts_and_answers(setup):
    assert web.handler(event(), Context(12500))["statusCode"] == 200


def test_addresses_in_one_slash_64_are_one_visitor(setup):
    call(event(address="2001:db8:1:2:aaaa::1:5000"))
    call(event(address="2001:db8:1:2:bbbb::9:6000"))
    call(event(address="2001:db8:1:3::1:5000"))
    assert setup.taken[0] == setup.taken[1] == "2001:db8:1:2::/64"
    assert setup.taken[2] == "2001:db8:1:3::/64"


def test_an_ipv4_mapped_address_is_the_plain_ipv4_visitor(setup):
    call(event(address="::ffff:203.0.113.7:5000"))
    call(event(address="203.0.113.7:6000"))
    assert setup.taken == ["203.0.113.7", "203.0.113.7"]


def test_a_forwarded_list_of_addresses_is_503_with_no_count(setup):
    status, body, _ = call(event(address="1.2.3.4:1, 203.0.113.7:5"))
    assert (status, body) == (503, UNAVAILABLE)
    assert setup.taken == [] and setup.asked == [] and setup.client.chat_calls == 0


class Aws:
    """Parameter Store and a counter table in moto, with the index load stubbed."""

    def __init__(self, monkeypatch):
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        monkeypatch.setenv("OPENAI_KEY_PARAM", "/housing/openai-key")
        monkeypatch.setenv("SALT_PARAM", "/housing/salt")
        monkeypatch.setenv("TABLE", "housing-limits")
        monkeypatch.setenv("DAILY_LIMIT", "200")
        self.loads = 0
        self.vectors = np.zeros((1, 2))
        monkeypatch.setattr(web, "cached", {})
        monkeypatch.setattr(web, "load_index", self.load_index)

    def load_index(self, chunk_words):
        self.loads += 1
        assert chunk_words == 0
        return types.SimpleNamespace(vectors=self.vectors)

    def create(self):
        ssm = boto3.client("ssm")
        ssm.put_parameter(Name="/housing/openai-key", Value="sk-test-value", Type="SecureString")
        ssm.put_parameter(Name="/housing/salt", Value="salt-value", Type="SecureString")
        self.table = boto3.resource("dynamodb").create_table(
            TableName="housing-limits", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}])


@pytest.fixture
def aws(monkeypatch):
    state = Aws(monkeypatch)
    with mock_aws():
        state.create()
        yield state


def test_resources_come_from_the_named_parameters_decrypted_and_the_named_table(aws):
    loaded = web.build_resources()
    assert loaded.key == "sk-test-value" and loaded.salt == "salt-value"
    assert loaded.table.name == "housing-limits"
    assert loaded.index.vectors is aws.vectors


def test_an_index_without_vectors_is_503_with_no_count_and_the_next_request_tries_again(aws, monkeypatch):
    aws.vectors = None
    monkeypatch.setattr(web, "make_client", lambda *args: pytest.fail("model must not be reached"))
    for _ in range(2):
        status, body, _ = call(event())
        assert (status, body) == (503, UNAVAILABLE)
    assert aws.loads == 2 and web.cached == {}
    assert aws.table.scan()["Items"] == []


def test_the_client_has_the_set_timeout_attempts_deadline_and_a_ledger_per_new_york_day(monkeypatch, tmp_path):
    monkeypatch.setattr(web, "LEDGER_DIR", tmp_path)
    deadline = time.monotonic() + 20
    late = datetime(2026, 12, 20, 4, 59, tzinfo=timezone.utc)
    early = datetime(2026, 12, 20, 5, 1, tzinfo=timezone.utc)
    client = web.make_client("sk-test-value", late, deadline)
    assert (client.timeout, client.attempts, client.deadline, client.key) == (6, 2, deadline, "sk-test-value")
    assert client.ledger.path == tmp_path / "spend-2026-12-19.json"
    assert web.make_client("sk-test-value", early, deadline).ledger.path == tmp_path / "spend-2026-12-20.json"


REFUSED_FIELDS = {"status", "message", "notice"}


def refusal_log_line(setup, monkeypatch, capsys, reply):
    setup.client.replies = [reply]
    monkeypatch.setattr(web.service, "ask", real_ask)
    status, body, _ = call(event())
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    return status, body, lines[-1]


@pytest.mark.parametrize("reply, who", [
    (json.dumps({"supported": False}), "model"),
    (json.dumps({"supported": True, "answer": "Yes.", "citations": [{"passage": "P1", "quote": "words that are not on that page at all"}]}), "code check"),
    ("not json", "code check"),
])
def test_the_log_tells_a_model_refusal_from_a_code_check_refusal_and_the_reply_does_not(setup, monkeypatch, capsys, reply, who):
    status, body, line = refusal_log_line(setup, monkeypatch, capsys, reply)
    assert status == 200 and set(body) == REFUSED_FIELDS and body["status"] == "refused"
    assert line["refused_by"] == who and QUESTION not in json.dumps(line)


def test_a_blank_answer_is_logged_as_a_code_check_refusal(setup, monkeypatch, capsys):
    blank = json.dumps({"supported": True, "answer": "  ", "citations": [{"passage": "P1", "quote": "The owner must return the deposit within 14 days."}]})
    status, body, line = refusal_log_line(setup, monkeypatch, capsys, blank)
    assert set(body) == REFUSED_FIELDS and line["refused_by"] == "code check"


def test_an_answered_reply_has_exactly_the_fields_the_page_reads_and_logs_no_refusal(setup, monkeypatch, capsys):
    good = json.dumps({"supported": True, "answer": "Fourteen days.", "citations": [{"passage": "P1", "quote": "The owner must return the deposit within 14 days."}]})
    status, body, line = refusal_log_line(setup, monkeypatch, capsys, good)
    assert set(body) == {"status", "answer", "sources", "notice"} and body["status"] == "answered"
    assert line["refused_by"] is None


def test_the_shared_answer_is_not_changed_by_the_handler(setup, monkeypatch):
    refused = {"status": "refused", "message": "m", "notice": "n", "refused_by": "model"}
    monkeypatch.setattr(web.service, "ask", lambda *a, **k: refused)
    assert call(event())[1] == {"status": "refused", "message": "m", "notice": "n"}
    assert refused["refused_by"] == "model"


def test_boto3_credential_lines_are_not_logged_on_lambda():
    assert logging.getLogger("botocore").level == logging.WARNING
