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
    """Fetch each source once and report every checksum. Stops at the end if any document differs from its listed one."""
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    changed = []
    for source in load_sources():
        target = PDF_DIR / source["file"]
        if not target.exists():
            target.write_bytes(fetch(source["url"]))
        found = sha256_of(target)
        if found != source["sha256"]:
            changed.append(source["id"])
        state = "CHANGED since listed" if source["id"] in changed else "same as listed"
        print(f"{source['id']}: {state} ({found[:12]})")
    if changed:
        raise SystemExit(f"checksum differs from sources.json: {', '.join(changed)}")
