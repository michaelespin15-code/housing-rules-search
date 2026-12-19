import json

from housing_search.paths import QUESTIONS_FILE

REFUSE = "refuse"


def load_questions(path=QUESTIONS_FILE, split=None):
    with open(path) as handle:
        rows = [json.loads(line) for line in handle]
    return [row for row in rows if split in (None, row["split"])]


def is_refusal(question):
    return question["expected"] == [REFUSE]


def parse_group(group):
    """'abcs:4|ag-guide:50' means a hit on either page satisfies this group."""
    pairs = []
    for item in group.split("|"):
        doc, page = item.rsplit(":", 1)
        pairs.append((doc, int(page)))
    return pairs


def expected_groups(question):
    if is_refusal(question):
        return []
    return [parse_group(group) for group in question["expected"]]


def check_labels(questions, pages):
    """Return a list of problems: unknown pages, or a key phrase that no expected page contains."""
    text_by_page = {(page["doc"], page["page"]): page["text"].lower() for page in pages}
    problems = []
    for question in questions:
        wanted_text = []
        for group in expected_groups(question):
            for pair in group:
                if pair not in text_by_page:
                    problems.append(f"{question['id']}: no such page {pair}")
                else:
                    wanted_text.append(text_by_page[pair])
        phrases = question.get("answer_contains")
        if phrases and not any(phrase.lower() in text for phrase in phrases for text in wanted_text):
            problems.append(f"{question['id']}: none of {phrases} on the expected pages")
    return problems
