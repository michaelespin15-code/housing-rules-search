import base64
import binascii
import ipaddress
import json
import logging
import os
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.config import Config

from housing_search import limits, service
from housing_search.openai_client import OpenAIClient
from housing_search.search import load_index
from housing_search.spend import Ledger

ASK_PATH = "/api/ask"
MAX_QUESTION_CHARS = 300
MAX_BODY_CHARS = 5000
LEDGER_DIR = Path("/tmp")
WHOLE_PAGES = 0
AWS_CONFIG = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 2})
LAMBDA_SECONDS = 30
SECONDS_KEPT_BACK = 2
MIN_SECONDS_BEFORE_COUNT = 10
HEADERS = {"content-type": "application/json", "cache-control": "no-store"}
BAD_QUESTION = {"status": "error", "code": "bad_question"}
UNAVAILABLE = {"status": "error", "code": "unavailable"}
NOT_FOUND = {"status": "error", "code": "not_found"}

logging.getLogger("botocore").setLevel(logging.WARNING)

cached = {}


def read_parameter(ssm, name):
    value = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    if not value:
        raise ValueError("empty parameter")
    return value


def build_resources():
    ssm = boto3.client("ssm", config=AWS_CONFIG)
    index = load_index(WHOLE_PAGES)
    if index.vectors is None:
        raise ValueError("index has no vectors")
    return types.SimpleNamespace(
        index=index,
        key=read_parameter(ssm, os.environ["OPENAI_KEY_PARAM"]),
        salt=read_parameter(ssm, os.environ["SALT_PARAM"]),
        table=boto3.resource("dynamodb", config=AWS_CONFIG).Table(os.environ["TABLE"]),
    )


def resources():
    if "resources" not in cached:
        cached["resources"] = build_resources()
    return cached["resources"]


def make_client(key, now, deadline):
    ledger = Ledger(path=LEDGER_DIR / f"spend-{limits.new_york_date(now)}.json")
    return OpenAIClient(ledger=ledger, key=key, timeout=6, attempts=2, deadline=deadline)


def deadline_for(started, context):
    seconds = LAMBDA_SECONDS
    if context is not None:
        seconds = min(seconds, context.get_remaining_time_in_millis() / 1000)
    return started + seconds - SECONDS_KEPT_BACK


def daily_limit():
    text = os.environ.get("DAILY_LIMIT", "")
    if not (text.isascii() and text.isdigit()):
        raise ValueError("DAILY_LIMIT is not a whole number")
    return int(text)


def route_matches(event):
    http = (event.get("requestContext") or {}).get("http") or {}
    return http.get("method") == "POST" and event.get("rawPath") == ASK_PATH


def read_question(event):
    """The trimmed question, or None when the request is not a question of 1 to 300 characters."""
    body = event.get("body")
    if not isinstance(body, str) or len(body) > MAX_BODY_CHARS:
        return None
    try:
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True).decode()
        data = json.loads(body)
    except (binascii.Error, ValueError):
        return None
    question = data.get("question") if isinstance(data, dict) else None
    if not isinstance(question, str):
        return None
    question = question.strip()
    return question if 1 <= len(question) <= MAX_QUESTION_CHARS else None


def visitor_address(event):
    """The viewer's IPv4 address, or the /64 network of an IPv6 one, as text. Raises when it is not one address."""
    address = (event.get("headers") or {}).get("cloudfront-viewer-address")
    if not isinstance(address, str):
        raise ValueError("no viewer address")
    host = address.strip()
    if ":" in host:
        host = host.rsplit(":", 1)[0]
    parsed = ipaddress.ip_address(host.strip("[]"))
    if parsed.version == 6 and parsed.ipv4_mapped:
        parsed = parsed.ipv4_mapped
    if parsed.version == 4:
        return str(parsed)
    return str(ipaddress.ip_network(f"{parsed}/64", strict=False))


def answer(event, now, deadline):
    """Returns (status code, body, refused_by). Raises for anything that should answer 503."""
    if not route_matches(event):
        return 404, NOT_FOUND, None
    question = read_question(event)
    if question is None:
        return 400, BAD_QUESTION, "input"
    visitor = visitor_address(event)
    per_day = daily_limit()
    loaded = resources()
    if deadline - time.monotonic() < MIN_SECONDS_BEFORE_COUNT:
        raise TimeoutError("too little time left")
    scope = limits.take(loaded.table, visitor, now, loaded.salt, per_day=per_day)
    if scope:
        return 429, {"status": "limited", "scope": scope}, scope
    result = service.ask(question, loaded.index, make_client(loaded.key, now, deadline))
    return 200, {key: value for key, value in result.items() if key != "refused_by"}, result.get("refused_by")


def respond(status, body):
    return {"statusCode": status, "headers": dict(HEADERS), "body": json.dumps(body)}


def log_line(status, started, refused_by, error=None):
    line = {"status": status, "seconds": round(time.monotonic() - started, 3), "refused_by": refused_by}
    if error:
        line["error"] = error
    print(json.dumps(line))


def handler(event, context):
    started = time.monotonic()
    try:
        status, body, refused_by = answer(event, datetime.now(timezone.utc), deadline_for(started, context))
        error = None
    except Exception as failure:
        status, body, refused_by, error = 503, UNAVAILABLE, "unavailable", type(failure).__name__
    log_line(status, started, refused_by, error)
    return respond(status, body)
