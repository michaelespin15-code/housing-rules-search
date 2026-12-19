import json

from housing_search.paths import SPEND_FILE

CEILING_DOLLARS = 0.50
PRICE_PER_MILLION = {
    "text-embedding-3-small": {"input": 0.02, "output": 0.0},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
}
CHARS_PER_TOKEN = 3.0


class SpendCeiling(Exception):
    pass


def dollars_for(model, input_tokens, output_tokens):
    price = PRICE_PER_MILLION[model]
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000


def worst_case_dollars(model, input_chars, max_output_tokens):
    return dollars_for(model, int(input_chars / CHARS_PER_TOKEN) + 1, max_output_tokens)


class Ledger:
    """Running total of money spent on paid calls, kept on disk so a restart cannot reset it."""

    def __init__(self, path=SPEND_FILE, ceiling=CEILING_DOLLARS):
        self.path = path
        self.ceiling = ceiling
        self.spent = json.loads(path.read_text())["spent_usd"] if path.exists() else 0.0

    def allow(self, model, input_chars, max_output_tokens):
        worst = worst_case_dollars(model, input_chars, max_output_tokens)
        if self.spent + worst > self.ceiling:
            raise SpendCeiling(f"spent ${self.spent:.4f}; the next call could reach ${self.spent + worst:.4f}, over ${self.ceiling:.2f}")

    def record(self, model, input_tokens, output_tokens):
        cost = dollars_for(model, input_tokens, output_tokens)
        self.spent += cost
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_name(self.path.name + ".partial")
        partial.write_text(json.dumps({"spent_usd": round(self.spent, 6)}))
        partial.replace(self.path)
        return cost
