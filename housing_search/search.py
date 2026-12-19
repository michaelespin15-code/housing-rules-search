import json
import math
import re
from collections import Counter

import numpy as np

from housing_search.ingest import build_chunks, load_pages
from housing_search.paths import index_dir

METHODS = ("keyword", "vector", "hybrid")
STOPWORDS = frozenset("a an and are as at be by can do does for from has have how i if in is it its my me of on or so that the their them there they this to was what when where which who will with you your".split())
BM25_K1 = 1.5
BM25_B = 0.75
FUSION_K = 60
CANDIDATES = 50


def stem(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(word) for word in words if word not in STOPWORDS]


class Bm25:
    def __init__(self, texts):
        self.term_counts = [Counter(tokenize(text)) for text in texts]
        self.lengths = [sum(counts.values()) for counts in self.term_counts]
        self.average_length = sum(self.lengths) / max(len(texts), 1)
        document_frequency = Counter()
        for counts in self.term_counts:
            document_frequency.update(counts.keys())
        total = len(texts)
        self.idf = {term: math.log(1 + (total - freq + 0.5) / (freq + 0.5)) for term, freq in document_frequency.items()}

    def scores(self, query):
        terms = tokenize(query)
        result = []
        for counts, length in zip(self.term_counts, self.lengths):
            score = 0.0
            for term in terms:
                frequency = counts.get(term, 0)
                if frequency:
                    norm = frequency + BM25_K1 * (1 - BM25_B + BM25_B * length / self.average_length)
                    score += self.idf[term] * frequency * (BM25_K1 + 1) / norm
            result.append(score)
        return result


def rank_by_score(scores, limit):
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    return [i for i in order[:limit] if scores[i] > 0]


def fuse(rankings, limit):
    """Reciprocal rank fusion: each list adds 1/(60 + rank) to a chunk's score."""
    fused = Counter()
    for ranking in rankings:
        for rank, chunk_index in enumerate(ranking, start=1):
            fused[chunk_index] += 1 / (FUSION_K + rank)
    return [index for index, _ in fused.most_common(limit)]


def collapse_to_pages(chunks, ranking, k):
    """Keep the best chunk of each page, in rank order, so top-k means k different pages."""
    hits, seen = [], set()
    for chunk_index in ranking:
        chunk = chunks[chunk_index]
        page_key = (chunk["doc"], chunk["page"])
        if page_key not in seen:
            seen.add(page_key)
            hits.append(chunk)
        if len(hits) == k:
            break
    return hits


class SearchIndex:
    def __init__(self, chunks, vectors=None):
        self.chunks = chunks
        self.vectors = vectors
        self.bm25 = Bm25([chunk["text"] for chunk in chunks])

    def rankings(self, query, query_vector=None):
        keyword = rank_by_score(self.bm25.scores(query), CANDIDATES)
        vector = []
        if query_vector is not None and self.vectors is not None:
            similarity = self.vectors @ np.asarray(query_vector, dtype=np.float32)
            vector = [i for i in np.argsort(-similarity)[:CANDIDATES]]
        return {"keyword": keyword, "vector": vector, "hybrid": fuse([keyword, vector], CANDIDATES)}

    def search(self, query, method, k=5, query_vector=None):
        ranking = self.rankings(query, query_vector)[method]
        return collapse_to_pages(self.chunks, ranking, k)


def normalize_rows(matrix):
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


def build_index(chunk_words, client, pages=None):
    pages = pages if pages is not None else load_pages()
    chunks = build_chunks(pages, chunk_words)
    vectors = normalize_rows(np.asarray(client.embed([chunk["text"] for chunk in chunks]), dtype=np.float32))
    folder = index_dir(chunk_words)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "chunks.jsonl", "w") as handle:
        handle.writelines(json.dumps(chunk) + "\n" for chunk in chunks)
    np.save(folder / "vectors.npy", vectors)
    return SearchIndex(chunks, vectors)


def load_index(chunk_words, with_vectors=True):
    folder = index_dir(chunk_words)
    chunks = [json.loads(line) for line in open(folder / "chunks.jsonl")]
    vectors = np.load(folder / "vectors.npy") if with_vectors and (folder / "vectors.npy").exists() else None
    return SearchIndex(chunks, vectors)
