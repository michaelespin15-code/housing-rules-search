import hashlib
import json
import urllib.request

from housing_search.paths import PDF_DIR, SOURCES_FILE

USER_AGENT = "housing-rules-search/0.1 (personal research project)"


def load_sources():
    return json.loads(SOURCES_FILE.read_text())


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def download_all():
    """Fetch each source once, refuse a block, and report any checksum that moved."""
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    for source in load_sources():
        target = PDF_DIR / source["file"]
        if not target.exists():
            target.write_bytes(fetch(source["url"]))
        found = sha256_of(target)
        state = "same as listed" if found == source["sha256"] else "CHANGED since listed"
        print(f"{source['id']}: {state} ({found[:12]})")
