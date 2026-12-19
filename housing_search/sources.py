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


def holds_listed_bytes(target, source):
    return target.exists() and sha256_of(target) == source["sha256"]


def write_whole(target, content):
    """The real name only ever holds a complete file: write beside it, then rename."""
    partial = target.with_name(target.name + ".partial")
    partial.write_bytes(content)
    partial.replace(target)


def download_one(source):
    """True when the file on disk now matches the listed checksum. Bad bytes are never kept."""
    target = PDF_DIR / source["file"]
    if holds_listed_bytes(target, source):
        print(f"{source['id']}: same as listed ({source['sha256'][:12]})")
        return True
    content = fetch(source["url"])
    found = hashlib.sha256(content).hexdigest()
    if found == source["sha256"]:
        write_whole(target, content)
        print(f"{source['id']}: same as listed ({found[:12]})")
        return True
    target.unlink(missing_ok=True)
    print(f"{source['id']}: CHANGED since listed ({found[:12]})")
    return False


def download_all():
    """Fetch what is missing or wrong, once each. Exits non-zero naming every document that still fails its checksum."""
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    changed = [source["id"] for source in load_sources() if not download_one(source)]
    if changed:
        raise SystemExit(f"checksum differs from sources.json: {', '.join(changed)}. The publisher may have changed it; the files that differ were not kept.")
