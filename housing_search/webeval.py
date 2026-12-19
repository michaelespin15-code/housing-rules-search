import argparse
import contextlib
import json
import os
import re
import time
import types
from datetime import date
from unittest import mock

from botocore.exceptions import ClientError

from housing_search import web
from housing_search.evalrun import PASSAGES_PER_ANSWER, git_head, has_key_phrase, judge, load_results, mean, save_results
from housing_search.openai_client import api_key_from_environment
from housing_search.paths import RESULTS_DIR
from housing_search.questions import is_refusal, load_questions
from housing_search.search import load_index
from housing_search.sources import load_sources
from housing_search.spend import Ledger

RESULT_NAME = "web.json"
BUDGET_DOLLARS = 0.03
SPLITS = ("test", "dev")
SAVED_METHOD = "vector"
RATES = ("cites_expected", "key_phrase", "correct_refusal", "wrong_refusal")
GATED_RATES = ("cites_expected", "correct_refusal")
PAGE_MARK = "#page="


class OverBudget(Exception):
    pass


class MemoryCounter:
    """Stands in for the DynamoDB table: counts per key and refuses an add at the limit, as the condition does."""

    def __init__(self):
        self.counts = {}

    def update_item(self, Key, ExpressionAttributeValues, **options):
        key, limit = Key["pk"], ExpressionAttributeValues[":limit"]
        if self.counts.get(key, 0) >= limit:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
        self.counts[key] = self.counts.get(key, 0) + 1
        return {}


class FakeModel:
    """A model that costs nothing: a fixed vector, and an answer that quotes the first words of passage P1."""

    def __init__(self, dimension):
        self.dimension = dimension

    def embed(self, texts):
        return [[1.0] * self.dimension for _ in texts]

    def chat(self, messages, max_tokens=350, temperature=0.3):
        first = re.search(r"\[P1\][^\n]*\n(.*?)(?:\n\n\[P2\]|\n\nQuestion:)", messages[-1]["content"], re.S).group(1)
        quote = " ".join(first.split()[:12])
        return json.dumps({"supported": True, "answer": "Fake answer.", "citations": [{"passage": "P1", "quote": quote}]})


def evaluation_resources(key):
    return types.SimpleNamespace(index=load_index(web.WHOLE_PAGES), key=key, salt="evaluation", table=MemoryCounter())


def visitor_address(number):
    return f"10.1.{number // 250}.{number % 250 + 1}:40000"


def event_for(text, number):
    return {"version": "2.0", "rawPath": web.ASK_PATH, "isBase64Encoded": False,
            "headers": {"cloudfront-viewer-address": visitor_address(number)},
            "requestContext": {"http": {"method": "POST", "path": web.ASK_PATH}},
            "body": json.dumps({"question": text})}


def id_by_url():
    return {source["url"]: source["id"] for source in load_sources()}


def cited_pages(body, ids):
    pairs = {(ids[source["url"].split(PAGE_MARK)[0]], source["page"]) for source in body["sources"]}
    return [{"doc": doc, "page": page} for doc, page in sorted(pairs)]


def record_for(question, reply, seconds, ids):
    code = reply["statusCode"]
    record = {"id": question["id"], "status_code": code, "status": "ok" if code == 200 else f"http:{code}",
              "answered": False, "cited": [], "has_key_phrase": False, "seconds": round(seconds, 2)}
    body = json.loads(reply["body"])
    if code == 200 and body["status"] == "answered":
        record.update(answered=True, cited=cited_pages(body, ids), has_key_phrase=has_key_phrase(question, body["answer"]))
    return record


def run_questions(questions, ids, spent=None):
    start = spent() if spent else 0.0
    records = []
    for number, question in enumerate(questions, start=1):
        started = time.monotonic()
        reply = web.handler(event_for(question["question"], number), None)
        records.append(record_for(question, reply, time.monotonic() - started, ids))
        print(f"{question['id']}: {records[-1]['status_code']} in {records[-1]['seconds']} s")
        used = spent() - start if spent else 0.0
        if used > BUDGET_DOLLARS:
            raise OverBudget(f"spent ${used:.4f} after {number} questions, over ${BUDGET_DOLLARS}")
    return records


def inside(rate, low, high):
    return low <= round(rate, 4) <= high


def rate_beside_saved(rate, saved):
    return {"rate": round(rate, 4), "saved_low": saved["low"], "saved_high": saved["high"],
            "inside": inside(rate, saved["low"], saved["high"])}


def flag_rate(questions, by_id, flag):
    return mean([1.0 if judge(question, by_id[question["id"]])[flag] else 0.0 for question in questions])


def summarize_split(questions, records, saved):
    by_id = {record["id"]: record for record in records}
    answerable = [q for q in questions if not is_refusal(q)]
    groups = {"cites_expected": answerable, "key_phrase": [q for q in answerable if q.get("answer_contains")],
              "correct_refusal": [q for q in questions if is_refusal(q)], "wrong_refusal": answerable}
    summary = {name: rate_beside_saved(flag_rate(groups[name], by_id, name), saved[name]) for name in RATES}
    summary["questions"] = len(questions)
    summary["replies_not_200"] = sum(by_id[q["id"]]["status_code"] != 200 for q in questions)
    return summary


def summarize_web(questions, records, saved_summary):
    result = {}
    for split in SPLITS:
        subset = [q for q in questions if q["split"] == split]
        if subset:
            result[split] = summarize_split(subset, records, saved_summary[split]["methods"][SAVED_METHOD])
    return result


def outside_ranges(summary):
    return [f"{split} {name}" for split, rates in summary.items() for name in GATED_RATES if not rates[name]["inside"]]


def refuse_second_paid_run():
    if (RESULTS_DIR / RESULT_NAME).exists():
        raise SystemExit(f"{RESULT_NAME} already exists: the paid run is done once; report it, do not repeat it")


def evaluate(questions, dry_run):
    saved = load_results()["summary"]
    key = "fake" if dry_run else api_key_from_environment()
    resources = evaluation_resources(key)
    patches = [mock.patch.dict(web.cached, {"resources": resources}), mock.patch.dict(os.environ, {"DAILY_LIMIT": "200"})]
    if dry_run:
        patches.append(mock.patch.object(web, "OpenAIClient", lambda **options: FakeModel(resources.index.vectors.shape[1])))
        spent = None
    else:
        patches.append(mock.patch.object(web, "Ledger", lambda path: Ledger()))
        spent = lambda: Ledger().spent
    started_at = Ledger().spent
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        records = run_questions(questions, id_by_url(), spent)
    summary = summarize_web(questions, records, saved)
    return {"meta": {"date": str(date.today()), "code_version": git_head(), "through": "web.handler", "dry_run": dry_run,
                     "client": {"timeout": 6, "attempts": 2, "model": "gpt-4o-mini", "temperature": 0.3},
                     "passages_per_answer": PASSAGES_PER_ANSWER, "questions": len(questions),
                     "replies_not_200": sum(record["status_code"] != 200 for record in records),
                     "spent_usd_before": started_at, "spent_usd_after": Ledger().spent,
                     "saved_ranges_from": "latest.json vector"},
            "answers": records, "summary": summary}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Ask the 47 questions once through web.handler and judge the replies.")
    parser.add_argument("--dry-run", action="store_true", help="a fake model and nothing saved")
    args = parser.parse_args(argv)
    if not args.dry_run:
        refuse_second_paid_run()
    results = evaluate(load_questions(), args.dry_run)
    print(json.dumps({"meta": results["meta"], "summary": results["summary"]}, indent=1))
    if not args.dry_run:
        save_results(results, RESULT_NAME)
    print("outside the saved ranges:", outside_ranges(results["summary"]) or "none")


if __name__ == "__main__":
    main()
