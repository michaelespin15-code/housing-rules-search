from housing_search import NOT_LEGAL_ADVICE
from housing_search.answer import REFUSAL, answer_question, source_by_id

TOP_PAGES = 5


def source_entry(citation, sources):
    source = sources[citation["doc"]]
    return {"title": source["title"], "publisher": source["publisher"], "edition": source["edition"],
            "page": citation["page"], "url": f"{source['url']}#page={citation['page']}", "quote": citation["quote"]}


def ask(question, index, client, sources=None):
    """Answer one question from the index. Nothing about the question is stored."""
    sources = sources or source_by_id()
    query_vector = client.embed([question])[0]
    hits = index.search(question, "vector", k=TOP_PAGES, query_vector=query_vector)
    result = answer_question(question, hits, client, sources)
    if not result["answered"] or not result["answer_only"].strip():
        return {"status": "refused", "message": REFUSAL, "notice": NOT_LEGAL_ADVICE}
    return {"status": "answered", "answer": result["answer_only"],
            "sources": [source_entry(citation, sources) for citation in result["citations"]],
            "notice": NOT_LEGAL_ADVICE}
