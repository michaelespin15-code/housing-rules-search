import json
import re
import zlib
from pathlib import Path

import numpy as np
import pytest

from housing_search.spend import Ledger

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_SOURCES = {
    "guide-a": {"id": "guide-a", "title": "Guide A", "publisher": "Test Agency", "edition": "2020", "url": "https://example.test/a.pdf"},
    "guide-b": {"id": "guide-b", "title": "Guide B", "publisher": "Test Agency", "edition": "2021", "url": "https://example.test/b.pdf"},
}


class FakeClient:
    """Stands in for the paid service: hashed word-count vectors, and a scripted chat reply."""

    def __init__(self, replies=None, tmp_path=None):
        self.replies = list(replies or [])
        self.chat_calls = 0
        self.ledger = Ledger(path=(tmp_path or Path("/nonexistent")) / "spend.json")

    def embed(self, texts):
        return [self.vector(text) for text in texts]

    @staticmethod
    def vector(text):
        vector = np.zeros(64)
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vector[zlib.crc32(word.encode()) % 64] += 1
        return vector.tolist()

    def chat(self, messages, max_tokens=350, temperature=0.3):
        self.chat_calls += 1
        return self.replies.pop(0) if self.replies else json.dumps({"supported": False})


@pytest.fixture
def pages():
    return [json.loads(line) for line in open(FIXTURES / "pages.jsonl")]


@pytest.fixture
def fake_sources():
    return FAKE_SOURCES
