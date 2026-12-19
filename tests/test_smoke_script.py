import os
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "smoke_lambda.sh"

STUB = """#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
case "$1" in
  create)
    count=$(grep -c '^docker create' "$STUB_LOG")
    if [ "$count" -gt "${STUB_CREATES_ALLOWED:-9}" ]; then echo "no port left" >&2; exit 1; fi
    echo "cid-$count" ;;
  inspect) echo false ;;
  logs) echo "boom from $2" ;;
esac
"""


@pytest.fixture
def run_script(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(STUB)
    (bin_dir / "docker").chmod(0o755)
    archive = tmp_path / "package.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("sources.json", "[]")
    log = tmp_path / "calls.log"
    log.write_text("")

    def run(**extra):
        environment = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "STUB_LOG": str(log), "SMOKE_START_WAIT": "0", **extra}
        done = subprocess.run(["bash", str(SCRIPT), str(archive)], capture_output=True, text=True, env=environment, timeout=60)
        return done, log.read_text().splitlines()

    return run


def test_logs_are_kept_when_a_function_crashes_at_start_and_both_containers_are_removed(run_script):
    done, calls = run_script()
    assert done.returncode != 0
    assert "boom from cid-1" in done.stdout + done.stderr
    assert "boom from cid-2" in done.stdout + done.stderr
    assert "docker rm cid-1 cid-2" in calls


def test_a_container_already_started_is_removed_when_the_next_cannot_be_created(run_script):
    done, calls = run_script(STUB_CREATES_ALLOWED="1")
    assert done.returncode != 0
    assert "docker rm cid-1" in calls
    assert not any(call.startswith("docker rm") and "cid-2" in call for call in calls)
