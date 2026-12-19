import json
import re

from housing_search import NOT_LEGAL_ADVICE
from housing_search.sources import load_sources

REFUSAL = "The documents do not say."
SYSTEM_PROMPT = (
    "You answer New York City housing questions using only the numbered passages you are given. "
    "Each passage comes from an official document with an edition date; rules change, so name the edition when it matters. "
    "If the passages do not answer the question, or the question asks for legal strategy, advice on what to do in a case, "
    "or a prediction, reply with {\"supported\": false}. "
    "Otherwise reply with JSON: {\"supported\": true, \"answer\": \"one to three plain sentences\", "
    "\"citations\": [{\"passage\": \"P1\", \"quote\": \"words copied exactly from that passage\"}]}. "
    "Every claim in the answer needs a citation. Quotes must be copied word for word, 4 to 25 words each. "
    "If two passages disagree, say so and cite both. When several passages each add something to the answer, cite each of them."
)


def source_by_id():
    return {source["id"]: source for source in load_sources()}


def passage_label(number):
    return f"P{number}"


def build_messages(question, hits, sources):
    blocks = []
    for number, hit in enumerate(hits, start=1):
        source = sources[hit["doc"]]
        header = f"[{passage_label(number)}] {source['title']} ({source['publisher']}, edition {source['edition']}), page {hit['page']}"
        blocks.append(f"{header}\n{hit['text']}")
    user = "Passages:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def squash(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def document_words(quote, page_text):
    """The page's own characters for a quote the check matched by letters and digits only."""
    wanted = squash(quote)
    kept = [(position, char) for position, char in enumerate(page_text.lower()) if squash(char)]
    found = "".join(char for _, char in kept).find(wanted) if wanted else -1
    if found < 0:
        return quote
    first, last = kept[found][0], kept[found + len(wanted) - 1][0]
    if first > 0 and page_text[first - 1] == "$":
        first -= 1
    if page_text[last + 1:last + 2] in ("%", "\u00b0"):
        last += 1
    if page_text[last + 1:last + 2] in (".", "?", "!"):
        last += 1
    words = re.sub(r"\s+", " ", page_text[first:last + 1])
    return quote if re.sub(r"\s", "", words) == re.sub(r"\s", "", quote) else words


def parse_reply(raw):
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def check_citations(data, hits):
    """Return the list of cited hits, or None if any cited passage was not retrieved or any quote is not in it."""
    citations = data.get("citations")
    if not data.get("supported") or not isinstance(data.get("answer"), str) or not citations:
        return None
    cited = []
    for citation in citations:
        if not isinstance(citation, dict):
            return None
        label, quote = citation.get("passage"), citation.get("quote")
        labels = [passage_label(number) for number in range(1, len(hits) + 1)]
        if label not in labels or not isinstance(quote, str) or len(squash(quote)) < 15:
            return None
        hit = hits[labels.index(label)]
        if squash(quote) not in squash(hit["text"]):
            return None
        cited.append(hit)
    return cited


def source_line(hit, sources):
    source = sources[hit["doc"]]
    return f"{source['title']}, edition {source['edition']}, page {hit['page']}: {source['url']}#page={hit['page']}"


def answer_question(question, hits, client, sources=None, temperature=0.3):
    """Ask the model with the retrieved passages. Any failed check returns the refusal, never an uncited answer."""
    sources = sources or source_by_id()
    raw = client.chat(build_messages(question, hits, sources), temperature=temperature)
    data = parse_reply(raw)
    cited = check_citations(data, hits) if data else None
    if cited is None:
        refused_by = "model" if data and data.get("supported") is False else "code check"
        return {"answered": False, "text": REFUSAL, "cited": [], "refused_by": refused_by}
    unique = list({(hit["doc"], hit["page"]): hit for hit in cited}.values())
    lines = [source_line(hit, sources) for hit in unique]
    text = data["answer"].strip() + "\n" + "\n".join(f"Source: {line}" for line in lines) + "\n" + NOT_LEGAL_ADVICE
    return {"answered": True, "text": text, "answer_only": data["answer"].strip(),
            "quotes": [citation["quote"] for citation in data["citations"]],
            "citations": [{"doc": hit["doc"], "page": hit["page"], "quote": document_words(citation["quote"], hit["text"])}
                          for hit, citation in zip(cited, data["citations"])],
            "cited": [{"doc": hit["doc"], "page": hit["page"]} for hit in unique]}
