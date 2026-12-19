import json
import os
import time
import urllib.error
import urllib.request

from housing_search.spend import Ledger

BASE_URL = "https://api.openai.com/v1"
EMBEDDING_MODEL = "text-embedding-3-small"
CHAT_MODEL = "gpt-4o-mini"
EMBED_BATCH = 64
MIN_SECONDS_LEFT = 1


class ApiError(Exception):
    pass


def api_key_from_environment():
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ApiError("Set OPENAI_API_KEY in the environment.")
    return key


def post_json(path, body, key, attempts=3, timeout=60, deadline=None):
    request = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    for attempt in range(attempts):
        attempt_timeout = timeout
        if deadline is not None:
            left = deadline - time.monotonic()
            if left < MIN_SECONDS_LEFT:
                raise ApiError(f"out of time before {path}")
            attempt_timeout = min(timeout, left)
        try:
            with urllib.request.urlopen(request, timeout=attempt_timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503) and attempt < attempts - 1:
                time.sleep(2 ** attempt)
                continue
            raise ApiError(f"HTTP {error.code} from {path}") from None
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt < attempts - 1:
                time.sleep(2 ** attempt)
                continue
            raise ApiError(f"network error on {path}: {type(error).__name__}") from None


class OpenAIClient:
    def __init__(self, ledger=None, key=None, timeout=60, attempts=3, deadline=None):
        self.key = key or api_key_from_environment()
        self.ledger = ledger or Ledger()
        self.timeout = timeout
        self.attempts = attempts
        self.deadline = deadline

    def post(self, path, body):
        return post_json(path, body, self.key, attempts=self.attempts, timeout=self.timeout, deadline=self.deadline)

    def embed(self, texts):
        vectors = []
        for start in range(0, len(texts), EMBED_BATCH):
            batch = texts[start:start + EMBED_BATCH]
            self.ledger.allow(EMBEDDING_MODEL, sum(len(text) for text in batch), 0)
            reply = self.post("/embeddings", {"model": EMBEDDING_MODEL, "input": batch})
            self.ledger.record(EMBEDDING_MODEL, reply["usage"]["prompt_tokens"], 0)
            vectors.extend(item["embedding"] for item in reply["data"])
        return vectors

    def chat(self, messages, max_tokens=350, temperature=0.3):
        self.ledger.allow(CHAT_MODEL, sum(len(m["content"]) for m in messages), max_tokens)
        body = {"model": CHAT_MODEL, "messages": messages, "max_tokens": max_tokens,
                "temperature": temperature, "response_format": {"type": "json_object"}}
        reply = self.post("/chat/completions", body)
        usage = reply["usage"]
        self.ledger.record(CHAT_MODEL, usage["prompt_tokens"], usage["completion_tokens"])
        return reply["choices"][0]["message"]["content"]
