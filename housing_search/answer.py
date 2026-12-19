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


CLOSERS = {")": "(", "]": "[", "\u201d": "\u201c"}
SENTENCE_ENDS = ".?!"


def squashed_with_owners(text):
    """squash(text), and for each kept character the index of the text character it came from."""
    kept, owners = [], []
    for position, char in enumerate(text):
        for letter in squash(char):
            kept.append(letter)
            owners.append(position)
    return "".join(kept), owners


def joins_digits(text, separator_at):
    before, after = separator_at - 1, separator_at + 1
    return text[separator_at] in ",." and before >= 0 and after < len(text) and text[before].isdigit() and text[after].isdigit()


def inside_number(text, inner, outer):
    """True when the digit at inner continues into the digit at outer, or past a comma or period to one beyond it."""
    if not text[inner].isdigit() or not 0 <= outer < len(text):
        return False
    if text[outer].isdigit():
        return True
    step = outer - inner
    beyond = outer + step
    return text[outer] in ",." and 0 <= beyond < len(text) and text[beyond].isdigit()


def cuts_a_number(text, first, last):
    return inside_number(text, first, first - 1) or inside_number(text, last, last + 1)


def find_quote(quote, page_text):
    """The page positions of the first match of the quote's letters and digits that does not start or end inside a number, or None."""
    wanted = squash(quote)
    if not wanted:
        return None
    squashed, owners = squashed_with_owners(page_text)
    found = squashed.find(wanted)
    while found >= 0:
        positions = owners[found:found + len(wanted)]
        if not cuts_a_number(page_text, positions[0], positions[-1]):
            return positions
        found = squashed.find(wanted, found + 1)
    return None


def grow_to_whole_words(text, first, last):
    while True:
        if first > 0 and text[first - 1].isalnum():
            first -= 1
        elif first > 1 and joins_digits(text, first - 1) and text[first].isdigit():
            first -= 2
        elif last + 1 < len(text) and text[last + 1].isalnum():
            last += 1
        elif last + 2 < len(text) and joins_digits(text, last + 1) and text[last].isdigit():
            last += 2
        else:
            return first, last


def unclosed(words, closer):
    return words.count(CLOSERS[closer]) > words.count(closer)


def add_closing_marks(text, first, last):
    ended = False
    while last + 1 < len(text):
        char = text[last + 1]
        if char in CLOSERS and unclosed(text[first:last + 1], char):
            last += 1
        elif char in SENTENCE_ENDS and not ended:
            ended = True
            last += 1
        else:
            return last
    return last


def spacing_between(page_gap, quote_gap):
    if not page_gap.strip() and not quote_gap.strip():
        return " " if quote_gap else ""
    return re.sub(r"\s+", " ", page_gap)


def joined_core(quote, page_text, page_owners):
    quote_owners = squashed_with_owners(quote)[1]
    core = [page_text[page_owners[0]]]
    for step in range(1, len(page_owners)):
        page_gap = page_text[page_owners[step - 1] + 1:page_owners[step]]
        quote_gap = quote[quote_owners[step - 1] + 1:quote_owners[step]]
        core.append(spacing_between(page_gap, quote_gap))
        core.append(page_text[page_owners[step]])
    return "".join(core), page_owners[0], page_owners[-1]


def document_words(quote, page_text):
    """The page's own characters for a quote the check matched by letters and digits only."""
    page_owners = find_quote(quote, page_text)
    if page_owners is None:
        return quote
    core, first, last = joined_core(quote, page_text, page_owners)
    start, end = grow_to_whole_words(page_text, first, last)
    if start > 0 and page_text[start - 1] == "$":
        start -= 1
    if page_text[end + 1:end + 2] in ("%", "\u00b0"):
        end += 1
    end = add_closing_marks(page_text, start, end)
    return page_text[start:first] + core + page_text[last + 1:end + 1]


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
        if find_quote(quote, hit["text"]) is None:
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
