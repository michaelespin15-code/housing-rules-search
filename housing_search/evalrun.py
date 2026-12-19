import hashlib
import json
import time

from housing_search.answer import answer_question, source_by_id
from housing_search.paths import DATA, RESULTS_DIR
from housing_search.questions import expected_groups, is_refusal
from housing_search.search import METHODS
from housing_search.spend import SpendCeiling

QUERY_VECTORS_FILE = DATA / "query_vectors.json"
PASSAGES_PER_ANSWER = 5


def query_key(text):
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def load_query_vectors(path=QUERY_VECTORS_FILE):
    return json.loads(path.read_text()) if path.exists() else {}


def embed_questions(questions, client, path=QUERY_VECTORS_FILE):
    cache = load_query_vectors(path)
    missing = [q["question"] for q in questions if query_key(q["question"]) not in cache]
    if missing:
        for text, vector in zip(missing, client.embed(missing)):
            cache[query_key(text)] = vector
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache))
    return cache


def pages_in(hits):
    return {(hit["doc"], hit["page"]) for hit in hits}


def covers_groups(question, pages):
    return all(any(pair in pages for pair in group) for group in expected_groups(question))


def retrieval_outcome(question, index, method, query_vector):
    hits = index.search(question["question"], method, k=5, query_vector=query_vector)
    return {"hit1": covers_groups(question, pages_in(hits[:1])), "hit5": covers_groups(question, pages_in(hits))}


def retrieval_table(questions, index, vectors_by_key):
    table = {}
    for question in questions:
        if is_refusal(question):
            continue
        vector = vectors_by_key.get(query_key(question["question"]))
        table[question["id"]] = {method: retrieval_outcome(question, index, method, vector) for method in METHODS}
    return table


def has_key_phrase(question, text):
    """Any one of answer_contains is enough. A question marked needs_all_phrases must have every one."""
    phrases = question.get("answer_contains")
    matches = [phrase.lower() in text.lower() for phrase in phrases or []]
    return bool(matches) and (all(matches) if question.get("needs_all_phrases") else any(matches))


def run_one(question, method, run_number, index, vectors_by_key, client, sources):
    vector = vectors_by_key.get(query_key(question["question"]))
    started = time.time()
    spent_before = client.ledger.spent
    record = {"run": run_number, "method": method, "id": question["id"], "status": "ok", "answered": False, "cited": [], "has_key_phrase": False}
    try:
        hits = index.search(question["question"], method, k=PASSAGES_PER_ANSWER, query_vector=vector)
        result = answer_question(question["question"], hits, client, sources)
        record.update(answered=result["answered"], cited=result["cited"])
        if result["answered"]:
            record.update(answer=result["answer_only"], quotes=result["quotes"], has_key_phrase=has_key_phrase(question, result["answer_only"]))
        else:
            record["refused_by"] = result["refused_by"]
    except SpendCeiling:
        record["status"] = "ceiling"
    except Exception as error:
        record["status"] = f"error:{type(error).__name__}"
    record["seconds"] = round(time.time() - started, 2)
    record["dollars"] = round(client.ledger.spent - spent_before, 6)
    return record


def run_answers(questions, index, vectors_by_key, client, runs=3, on_record=None):
    sources = source_by_id()
    records = []
    for run_number in range(1, runs + 1):
        for method in METHODS:
            for question in questions:
                record = run_one(question, method, run_number, index, vectors_by_key, client, sources)
                records.append(record)
                if on_record:
                    on_record(record)
    return records


def cited_pages(record):
    return {(item["doc"], item["page"]) for item in record["cited"]}


def judge(question, record):
    """Outcome flags for one answer record. A record that is missing or not 'ok' is a failure on every rate."""
    finished = record is not None and record["status"] == "ok"
    answered = finished and record["answered"]
    if is_refusal(question):
        return {"correct_refusal": finished and not record["answered"]}
    return {
        "cites_expected": answered and covers_groups(question, cited_pages(record)),
        "key_phrase": answered and record["has_key_phrase"],
        "wrong_refusal": not answered,
        "unfinished": not finished,
    }


def mean(values):
    return sum(values) / len(values) if values else 0.0


def rate_over_runs(flags_by_run):
    rates = [mean([1.0 if flag else 0.0 for flag in flags]) for flags in flags_by_run]
    return {"mean": round(mean(rates), 4), "low": round(min(rates), 4), "high": round(max(rates), 4)}


def summarize_method(questions, records, retrieval, method, runs):
    wanted = {q["id"] for q in questions}
    by_key = {(r["run"], r["id"]): r for r in records if r["method"] == method and r["id"] in wanted}
    answerable = [q for q in questions if not is_refusal(q)]
    refusals = [q for q in questions if is_refusal(q)]
    keyed = [q for q in answerable if q.get("answer_contains")]
    single_page = [q for q in answerable if len(q["expected"]) == 1]

    def per_run(group, flag):
        return [[judge(q, by_key.get((run, q["id"])))[flag] for q in group] for run in range(1, runs + 1)]

    done = [r for r in by_key.values() if r["status"] == "ok"]
    return {
        "answerable": len(answerable), "refusal_expected": len(refusals), "with_key_phrase": len(keyed),
        "single_group": len(single_page),
        "hit1": sum(retrieval[q["id"]][method]["hit1"] for q in single_page),
        "hit5": sum(retrieval[q["id"]][method]["hit5"] for q in answerable),
        "cites_expected": rate_over_runs(per_run(answerable, "cites_expected")),
        "key_phrase": rate_over_runs(per_run(keyed, "key_phrase")),
        "correct_refusal": rate_over_runs(per_run(refusals, "correct_refusal")),
        "wrong_refusal": rate_over_runs(per_run(answerable, "wrong_refusal")),
        "unfinished": len(questions) * runs - len(done),
        "seconds_per_answer": round(mean([r["seconds"] for r in done]), 2),
        "dollars_per_answer": round(mean([r["dollars"] for r in done]), 6),
    }


def summarize(questions, records, retrieval, runs):
    summary = {}
    for name, subset in (("test", [q for q in questions if q["split"] == "test"]),
                         ("dev", [q for q in questions if q["split"] == "dev"]),
                         ("all", questions)):
        summary[name] = {"questions": len(subset), "methods": {m: summarize_method(subset, records, retrieval, m, runs) for m in METHODS}}
    return summary


def save_results(results, name="latest.json"):
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / name).write_text(json.dumps(results, indent=1) + "\n")


def load_results(name="latest.json"):
    return json.loads((RESULTS_DIR / name).read_text())


def run_chunk_sweep(client, sizes):
    """Retrieval only, dev questions only: which chunk size finds the expected page most often in the top 5."""
    from housing_search.ingest import load_pages
    from housing_search.questions import load_questions
    from housing_search.search import build_index

    dev = load_questions(split="dev")
    vectors = embed_questions(dev, client)
    pages = load_pages()
    outcome = {}
    for size in sizes:
        index = build_index(size, client, pages)
        table = retrieval_table(dev, index, vectors)
        outcome[str(size)] = {"chunks": len(index.chunks), **{m: sum(row[m]["hit5"] for row in table.values()) for m in METHODS}, "of": len(table)}
    save_results({"split": "dev", "top": 5, "by_chunk_words": outcome}, "chunk-sweep.json")
    return outcome


def git_head():
    import subprocess
    from housing_search.paths import ROOT
    done = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return done.stdout.strip()


def run_evaluation(client, chunk_words, runs):
    from datetime import date

    from housing_search.questions import load_questions
    from housing_search.search import load_index

    questions = load_questions()
    vectors = embed_questions(questions, client)
    index = load_index(chunk_words)
    retrieval = retrieval_table(questions, index, vectors)
    records = []
    results = {"meta": {"date": str(date.today()), "chunk_words": chunk_words, "runs": runs, "passages_per_answer": PASSAGES_PER_ANSWER,
                        "model": "gpt-4o-mini", "embedding_model": "text-embedding-3-small", "temperature": 0.3,
                        "code_version": git_head()}}
    records.extend(run_answers(questions, index, vectors, client, runs, on_record=None))
    results.update(retrieval=retrieval, answers=records, summary=summarize(questions, records, retrieval, runs))
    results["meta"]["spent_usd_total_ledger"] = round(client.ledger.spent, 4)
    results["meta"]["unfinished_answers"] = sum(r["status"] != "ok" for r in records)
    save_results(results)
    return results
