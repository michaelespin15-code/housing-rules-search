import json
from datetime import datetime, timezone

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from housing_search.limits import take

SALT = "test-salt"
ADDRESS = "203.0.113.7"
NOON = datetime(2026, 12, 19, 17, 0, tzinfo=timezone.utc)


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        created = boto3.resource("dynamodb").create_table(
            TableName="limits", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}])
        yield created


def stored_items(table):
    return table.scan()["Items"]


def test_the_21st_question_from_one_visitor_is_refused(table):
    results = [take(table, ADDRESS, NOON, SALT) for _ in range(21)]
    assert results[:20] == [None] * 20 and results[20] == "visitor"


def test_a_refused_visitor_does_not_use_up_the_day(table):
    for _ in range(21):
        take(table, ADDRESS, NOON, SALT)
    day = [item for item in stored_items(table) if item["pk"].startswith("day#")][0]
    assert day["used"] == 20


def test_the_201st_question_overall_is_refused_by_the_day(table):
    results = [take(table, f"198.51.100.{number}", NOON, SALT, per_visitor=1) for number in range(201)]
    assert results[:200] == [None] * 200 and results[200] == "day"


def test_the_day_turns_over_at_midnight_new_york_time(table):
    before = datetime(2026, 12, 20, 4, 59, tzinfo=timezone.utc)
    after = datetime(2026, 12, 20, 5, 1, tzinfo=timezone.utc)
    assert take(table, ADDRESS, before, SALT, per_visitor=1) is None
    assert take(table, ADDRESS, before, SALT, per_visitor=1) == "visitor"
    assert take(table, ADDRESS, after, SALT, per_visitor=1) is None
    keys = sorted(item["pk"].split("#")[1] for item in stored_items(table) if item["pk"].startswith("day#"))
    assert keys == ["2026-12-19", "2026-12-20"]


def test_the_raw_address_is_stored_nowhere(table):
    take(table, ADDRESS, NOON, SALT)
    stored = json.dumps(stored_items(table), default=str)
    assert ADDRESS not in stored
    visitor = [item for item in stored_items(table) if item["pk"].startswith("visitor#")][0]
    assert len(visitor["pk"].split("#")[2]) == 32


def test_each_item_expires_in_two_days(table):
    take(table, ADDRESS, NOON, SALT)
    for item in stored_items(table):
        assert item["expires"] == int(NOON.timestamp()) + 2 * 24 * 60 * 60


def test_different_salts_give_different_visitor_keys(table):
    take(table, ADDRESS, NOON, "salt-one")
    take(table, ADDRESS, NOON, "salt-two")
    assert len([item for item in stored_items(table) if item["pk"].startswith("visitor#")]) == 2


def test_a_limit_of_zero_refuses_the_first_question(table):
    assert take(table, ADDRESS, NOON, SALT, per_day=0) == "day"
    assert take(table, ADDRESS, NOON, SALT, per_visitor=0) == "visitor"


def test_an_unreadable_counter_raises_instead_of_allowing(table):
    table.delete()
    with pytest.raises(ClientError):
        take(table, ADDRESS, NOON, SALT)
