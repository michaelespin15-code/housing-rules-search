import hashlib
import os
import shutil
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "package.sh"
MAX_ZIP_BYTES = 50 * 1024 * 1024
FORBIDDEN = (".pdf", ".env", "spend.json", "pypdf", "query_vectors.json")
NUMPY_CORE = "numpy/_core/_multiarray_umath.cpython-313-{}-linux-gnu.so"


def package_index_reachable():
    try:
        socket.create_connection(("pypi.org", 443), timeout=5).close()
        return True
    except OSError:
        return False


@pytest.fixture(scope="module", autouse=True)
def needs_package_index():
    if not package_index_reachable() and not os.environ.get("CI"):
        pytest.skip("pip cannot reach the package index from here")


def write_index(folder):
    folder.mkdir()
    (folder / "chunks.jsonl").write_text('{"doc": "abcs", "page": 1, "text": "one page"}\n')
    np.save(folder / "vectors.npy", np.ones((1, 4), dtype=np.float32))
    return folder


def build(index_dir, out, platform=None):
    environment = dict(os.environ)
    environment.pop("PACKAGE_PLATFORM", None)
    environment["PYTHON"] = sys.executable
    if platform:
        environment["PACKAGE_PLATFORM"] = platform
    return subprocess.run(["bash", str(SCRIPT), str(index_dir), str(out)], capture_output=True, text=True,
                          env=environment, timeout=300)


def names_in(path):
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("package")
    index = write_index(folder / "index_0")
    first, second = folder / "first.zip", folder / "second.zip"
    assert build(index, first).returncode == 0
    assert build(index, second).returncode == 0
    return first, second


def test_zip_is_small_and_complete(built):
    names = names_in(built[0])
    assert built[0].stat().st_size < MAX_ZIP_BYTES
    for wanted in ("housing_search/web.py", "sources.json", "index_0/chunks.jsonl", "index_0/vectors.npy",
                   "numpy/__init__.py", "tzdata/__init__.py"):
        assert wanted in names
    for name in names:
        assert not any(word in name for word in FORBIDDEN), name
        assert not name.startswith(("tests/", "evals/", "web/", "bin/")), name
        assert "__pycache__" not in name


def test_numpy_is_the_python_313_arm_build_by_default(built):
    assert NUMPY_CORE.format("aarch64") in names_in(built[0])


def test_platform_can_be_overridden_for_a_local_run(tmp_path):
    index = write_index(tmp_path / "index_0")
    assert build(index, tmp_path / "x86.zip", platform="manylinux2014_x86_64").returncode == 0
    assert NUMPY_CORE.format("x86_64") in names_in(tmp_path / "x86.zip")


def test_same_input_gives_the_same_file(built):
    assert names_in(built[0]) == names_in(built[1])
    assert digest(built[0]) == digest(built[1])


@pytest.mark.parametrize("missing", ["chunks.jsonl", "vectors.npy"])
def test_a_missing_index_file_stops_the_build_with_its_name(tmp_path, missing):
    index = write_index(tmp_path / "index_0")
    (index / missing).unlink()
    done = build(index, tmp_path / "out.zip")
    assert done.returncode != 0
    assert missing in done.stderr
    assert not (tmp_path / "out.zip").exists()


def copy_of_repo(destination):
    (destination / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, destination / "scripts" / "package.sh")
    shutil.copy(ROOT / "sources.json", destination)
    shutil.copytree(ROOT / "housing_search", destination / "housing_search", ignore=shutil.ignore_patterns("__pycache__"))
    return destination


def test_only_python_files_of_the_package_are_copied(tmp_path):
    repo = copy_of_repo(tmp_path / "repo")
    for planted in (".env", "spend.json", "notes.txt", "contract.pdf"):
        (repo / "housing_search" / planted).write_text("private")
    index = write_index(tmp_path / "index_0")
    done = subprocess.run(["bash", str(repo / "scripts" / "package.sh"), str(index), str(tmp_path / "out.zip")],
                          capture_output=True, text=True, env={**os.environ, "PYTHON": sys.executable}, timeout=300)
    assert done.returncode == 0, done.stderr
    names = names_in(tmp_path / "out.zip")
    assert "housing_search/web.py" in names
    assert [name for name in names if name.startswith("housing_search/") and not name.endswith(".py")] == []


def test_an_output_path_that_is_a_directory_is_named_as_one(tmp_path):
    index = write_index(tmp_path / "index_0")
    (tmp_path / "folder").mkdir()
    done = build(index, tmp_path / "folder")
    assert done.returncode != 0
    assert "package.sh:" in done.stderr and "is a directory" in done.stderr and "folder" in done.stderr
    assert list(tmp_path.rglob("*.partial")) == []


def test_an_output_folder_that_does_not_exist_stops_the_build_with_its_name(tmp_path):
    index = write_index(tmp_path / "index_0")
    done = build(index, tmp_path / "nowhere" / "out.zip")
    assert done.returncode != 0
    assert "package.sh:" in done.stderr and "nowhere" in done.stderr
    assert list(tmp_path.rglob("*.partial")) == []


def test_no_partial_file_is_left_after_a_failed_build(tmp_path):
    index = write_index(tmp_path / "index_0")
    done = build(index, tmp_path / "out.zip", platform="not_a_platform")
    assert done.returncode != 0
    assert list(tmp_path.rglob("*.partial")) == []
    assert not (tmp_path / "out.zip").exists()
