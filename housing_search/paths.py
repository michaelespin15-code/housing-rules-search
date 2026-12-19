import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("HOUSING_SEARCH_DATA", ROOT / "data"))
SOURCES_FILE = ROOT / "sources.json"
PDF_DIR = DATA / "pdf"
PAGES_FILE = DATA / "pages.jsonl"
SPEND_FILE = DATA / "spend.json"
QUESTIONS_FILE = ROOT / "evals" / "questions.jsonl"
RESULTS_DIR = ROOT / "evals" / "results"


def index_dir(chunk_words):
    return DATA / f"index_{chunk_words}"
