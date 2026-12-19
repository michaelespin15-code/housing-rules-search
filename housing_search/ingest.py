import json
import re

from housing_search.paths import PAGES_FILE, PDF_DIR
from housing_search.sources import holds_listed_bytes, load_sources


def clean_page_text(raw):
    text = raw.replace("\u00a0", " ")
    text = re.sub(r"-\n(?=[a-z])", "", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def read_pages(pdf_path):
    from pypdf import PdfReader
    reader = PdfReader(str(pdf_path))
    return [clean_page_text(page.extract_text() or "") for page in reader.pages]


def pages_for_source(source, pdf_dir):
    for number, text in enumerate(read_pages(pdf_dir / source["file"]), start=1):
        yield {"doc": source["id"], "page": number, "text": text}


def check_listed_files(pdf_dir):
    for source in load_sources():
        if not holds_listed_bytes(pdf_dir / source["file"], source):
            raise SystemExit(f"{source['id']}: {source['file']} is missing or does not match its checksum in sources.json; run download")


def ingest_all(pdf_dir=PDF_DIR, pages_file=PAGES_FILE):
    check_listed_files(pdf_dir)
    pages_file.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(pages_file, "w") as out:
        for source in load_sources():
            for page in pages_for_source(source, pdf_dir):
                out.write(json.dumps(page) + "\n")
                count += 1
    return count


def load_pages(pages_file=PAGES_FILE):
    with open(pages_file) as handle:
        return [json.loads(line) for line in handle]


def chunk_page(page, chunk_words, overlap_words=30):
    """Split one page into word windows. A chunk never crosses a page, so its page number is exact.
    chunk_words 0 keeps the whole page as one chunk."""
    words = page["text"].split()
    if not words:
        return []
    if chunk_words == 0 or len(words) <= chunk_words:
        windows = [words]
    else:
        step = chunk_words - overlap_words
        windows = [words[start:start + chunk_words] for start in range(0, len(words) - overlap_words, step)]
    return [{"doc": page["doc"], "page": page["page"], "text": " ".join(window)} for window in windows]


def build_chunks(pages, chunk_words):
    chunks = []
    for page in pages:
        for chunk in chunk_page(page, chunk_words):
            chunk["id"] = f"{chunk['doc']}:{chunk['page']}:{len(chunks)}"
            chunks.append(chunk)
    return chunks
