import json

from housing_search import NOT_LEGAL_ADVICE
from housing_search.answer import REFUSAL, document_words, find_quote
from housing_search.evalrun import load_results
from housing_search.ingest import load_pages
from housing_search.paths import ROOT
from housing_search.questions import load_questions
from housing_search.service import source_entry
from housing_search.sources import load_sources

EXAMPLE_IDS = ("tenant-06", "tenant-10", "tenant-02", "unanswerable-05")
SAVED_METHOD = "vector"
SAVED_RUN = 1
OUTPUT = ROOT / "web" / "src" / "examples.json"


def saved_row(results, name):
    for row in results["answers"]:
        if row["id"] == name and row["method"] == SAVED_METHOD and row["run"] == SAVED_RUN:
            return row
    raise ValueError(f"{name}: no {SAVED_METHOD} run {SAVED_RUN} in the saved results")


def page_for_quote(name, quote, cited, pages_by_key):
    for citation in cited:
        text = pages_by_key.get((citation["doc"], citation["page"]), "")
        if find_quote(quote, text) is not None:
            return citation
    raise ValueError(f"{name}: a quote is on none of the cited pages: {quote}")


def example_for(name, row, question, pages_by_key, sources):
    base = {"id": name, "question": question, "saved": True}
    if not row["answered"]:
        return {**base, "status": "refused", "message": REFUSAL, "notice": NOT_LEGAL_ADVICE}
    entries = []
    for quote in row["quotes"]:
        citation = page_for_quote(name, quote, row["cited"], pages_by_key)
        words = document_words(quote, pages_by_key[(citation["doc"], citation["page"])])
        entries.append(source_entry({**citation, "quote": words}, sources))
    return {**base, "status": "answered", "answer": row["answer"], "sources": entries, "notice": NOT_LEGAL_ADVICE}


def build_examples(results, questions, pages, source_list):
    sources = {source["id"]: source for source in source_list}
    pages_by_key = {(page["doc"], page["page"]): page["text"] for page in pages}
    question_text = {question["id"]: question["question"] for question in questions}
    examples = [example_for(name, saved_row(results, name), question_text[name], pages_by_key, sources)
                for name in EXAMPLE_IDS]
    documents = [{"title": source["title"], "edition": source["edition"], "url": source["url"]} for source in source_list]
    return {"documents": documents, "examples": examples}


def main():
    built = build_examples(load_results(), load_questions(), load_pages(), load_sources())
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(built, indent=2, ensure_ascii=False) + "\n")
    print(f"{len(built['examples'])} saved answers written to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
