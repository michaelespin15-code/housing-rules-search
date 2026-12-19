import hashlib
import os
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
PIP_OPTIONS_WITH_A_VALUE = {"--only-binary", "--target", "--platform", "--implementation", "--python-version", "--abi"}
NODE_WORDS = r"\b(npm|npx|node|yarn|pnpm|corepack)\b"


def load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())


def steps_using(job, action):
    return [step for step in job["steps"] if step.get("uses", "").startswith(action)]


def test_ci_gives_every_job_a_read_only_token():
    assert load("ci.yml")["permissions"] == {"contents": "read"}


def test_only_the_job_that_embeds_and_uploads_may_ask_for_an_identity_token():
    jobs = load("index.yml")["jobs"]
    assert jobs["prepare"]["permissions"] == {"contents": "read"}
    assert jobs["index"]["permissions"] == {"contents": "read", "id-token": "write"}
    assert jobs["index"]["needs"] == "prepare"


def test_the_job_without_a_token_holds_no_aws_step_and_no_key():
    text = str(load("index.yml")["jobs"]["prepare"])
    for word in ("aws", "AWS", "OPENAI", "ssm", "s3"):
        assert word not in text


def test_pages_pass_between_the_jobs_as_an_artifact():
    jobs = load("index.yml")["jobs"]
    assert steps_using(jobs["prepare"], "actions/upload-artifact@")
    assert steps_using(jobs["index"], "actions/download-artifact@")


def page_check_step():
    steps = load("index.yml")["jobs"]["prepare"]["steps"]
    position = next(number for number, step in enumerate(steps) if "PAGES_SHA256" in str(step))
    return position, steps


def test_the_pages_are_checked_after_ingest_and_before_they_are_handed_over():
    position, steps = page_check_step()
    assert "ingest" in steps[position - 1]["run"]
    assert steps[position + 1]["uses"].startswith("actions/upload-artifact@")


def test_pages_that_differ_from_the_measured_ones_stop_the_index(tmp_path):
    position, steps = page_check_step()
    (tmp_path / "pages.jsonl").write_text("other pages\n")
    environment = {**os.environ, "HOUSING_SEARCH_DATA": str(tmp_path), **steps[position]["env"]}
    differing = subprocess.run(["bash", "-e", "-c", steps[position]["run"]], env=environment, capture_output=True, text=True)
    assert differing.returncode != 0
    assert "no longer match" in differing.stdout
    environment["PAGES_SHA256"] = hashlib.sha256(b"other pages\n").hexdigest()
    same = subprocess.run(["bash", "-e", "-c", steps[position]["run"]], env=environment, capture_output=True, text=True)
    assert same.returncode == 0


def test_pypdf_is_pinned_to_the_version_that_made_the_measured_pages():
    assert '"pypdf==6.14.2"' in (ROOT / "pyproject.toml").read_text()


def test_the_role_is_a_secret_and_the_account_id_is_masked():
    credentials = steps_using(load("index.yml")["jobs"]["index"], "aws-actions/configure-aws-credentials@")[0]["with"]
    assert credentials["role-to-assume"] == "${{ secrets.AWS_ROLE_ARN }}"
    assert credentials["mask-aws-account-id"] is True


def test_the_embedding_job_installs_one_pinned_wheel_and_runs_the_checkout():
    commands = " ".join(step.get("run", "") for step in load("index.yml")["jobs"]["index"]["steps"])
    assert "pip install --no-deps --only-binary :all: numpy==2.2.6" in commands
    assert "python -m housing_search index" in commands
    assert "pip install -e" not in commands and "pip install ." not in commands and "pypdf" not in commands
    assert not any(step.get("uses", "").startswith("actions/setup-node@") for step in load("index.yml")["jobs"]["index"]["steps"])


def test_every_action_is_pinned_to_a_full_commit_hash():
    for name in ("ci.yml", "index.yml"):
        for job in load(name)["jobs"].values():
            for step in job["steps"]:
                if "uses" in step:
                    assert len(step["uses"].split("@")[1]) == 40, step["uses"]


def every_workflow():
    return [(path.name, yaml.safe_load(path.read_text())) for path in sorted(WORKFLOWS.glob("*.yml"))]


def token_jobs():
    found = []
    for name, document in every_workflow():
        for job_name, job in document["jobs"].items():
            permissions = job.get("permissions")
            if isinstance(permissions, dict) and "id-token" in permissions:
                found.append((name, job_name, job))
    return found


def pip_requirements(text):
    found = []
    for line in text.replace("\\\n", " ").splitlines():
        if "pip install" not in line:
            continue
        words = line.split("pip install", 1)[1].split()
        skip = False
        for word in words:
            if skip:
                skip = False
            elif word in PIP_OPTIONS_WITH_A_VALUE:
                skip = True
            elif not word.startswith("-"):
                found.append((line, word.strip("\"'")))
    return found


def pip_lines(text):
    return [line for line in text.replace("\\\n", " ").splitlines() if "pip install" in line]


def test_there_are_two_jobs_that_ask_for_an_identity_token():
    assert {(name, job_name) for name, job_name, _ in token_jobs()} == {("deploy.yml", "deploy"), ("index.yml", "index")}


def test_no_job_with_an_identity_token_runs_node_npm_or_a_node_setup():
    for name, job_name, job in token_jobs():
        for step in job["steps"]:
            assert not step.get("uses", "").startswith("actions/setup-node@"), (name, job_name)
            assert not re.search(NODE_WORDS, step.get("run", "")), (name, job_name, step.get("run"))


def test_a_job_with_an_identity_token_installs_only_pinned_wheels():
    checked = 0
    for name, job_name, job in token_jobs():
        for step in job["steps"]:
            for line in pip_lines(step.get("run", "")):
                checked += 1
                assert "--only-binary" in line and "--no-deps" in line, (name, job_name, line)
            for line, requirement in pip_requirements(step.get("run", "")):
                assert re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.$]+", requirement), (name, job_name, line)
    assert checked >= 1


def test_the_package_script_that_the_deploy_job_runs_installs_only_pinned_wheels():
    text = (ROOT / "scripts" / "package.sh").read_text()
    assert pip_lines(text)
    for line in pip_lines(text):
        assert "--only-binary" in line and "--no-deps" in line, line
    requirements = pip_requirements(text)
    assert requirements
    for line, requirement in requirements:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.$]+", requirement), line


def test_the_page_is_built_in_a_job_that_holds_no_identity_token_and_handed_over_as_an_artifact():
    jobs = load("deploy.yml")["jobs"]
    page, deploy = jobs["page"], jobs["deploy"]
    assert page["permissions"] == {"contents": "read"}
    assert page["needs"] == "tests" and page["if"] == deploy["if"] == "${{ vars.AWS_BUCKET != '' }}"
    commands = " ".join(step.get("run", "") for step in page["steps"])
    assert "npm ci" in commands and "npm run build" in commands
    assert not any("id-token" in str(step) or "aws" in str(step).lower() for step in page["steps"])
    (upload,) = steps_using(page, "actions/upload-artifact@")
    assert upload["with"]["path"] == "web/dist" and upload["with"]["if-no-files-found"] == "error"
    (download,) = steps_using(deploy, "actions/download-artifact@")
    assert download["with"]["name"] == upload["with"]["name"] and download["with"]["path"] == "web/dist"
    assert download["uses"] == steps_using(load("index.yml")["jobs"]["index"], "actions/download-artifact@")[0]["uses"]
    assert upload["uses"] == steps_using(load("index.yml")["jobs"]["prepare"], "actions/upload-artifact@")[0]["uses"]


def test_terraform_errors_reach_the_file_the_greps_read():
    steps = {step["id"]: step.get("run", "") for step in load("deploy.yml")["jobs"]["deploy"]["steps"] if "id" in step}
    assert '> "$RUNNER_TEMP/plan.txt" 2>&1' in steps["plan"]
    assert '> "$RUNNER_TEMP/apply.txt" 2>&1' in steps["apply"]
    for name in ("plan", "apply"):
        assert "grep -A8 'Error:'" in steps[name]


def test_no_workflow_asks_for_more_than_read_except_the_identity_token_of_the_two_jobs():
    for name, document in every_workflow():
        assert document["permissions"] == {"contents": "read"}, name
        for job_name, job in document["jobs"].items():
            permissions = job.get("permissions", {})
            assert isinstance(permissions, dict), (name, job_name)
            for scope, level in permissions.items():
                if scope == "id-token":
                    assert level == "write" and (name, job_name) in {("deploy.yml", "deploy"), ("index.yml", "index")}
                else:
                    assert level in ("read", "none"), (name, job_name, scope)


def test_no_step_prints_the_account_id_or_the_role():
    for name, document in every_workflow():
        for job_name, job in document["jobs"].items():
            for step in job.get("steps", []):
                run = step.get("run", "")
                for line in run.splitlines():
                    if "get-caller-identity" in line:
                        assert re.search(r">\s*/dev/null", line), (name, job_name, line)
                assert "secrets." not in run and "AWS_ROLE_ARN" not in run, (name, job_name)
                assert "secrets." not in str(step.get("env", {})), (name, job_name)
                if "uses" in step:
                    assert "secrets." not in str(step.get("with", {})) or step["uses"].startswith("aws-actions/configure-aws-credentials@"), (name, job_name)
                    if step["uses"].startswith("aws-actions/configure-aws-credentials@"):
                        assert step["with"]["mask-aws-account-id"] is True
                        assert step["with"]["role-to-assume"] == "${{ secrets.AWS_ROLE_ARN }}"


def run_lines(job):
    return [line for step in job.get("steps", []) for line in step.get("run", "").replace("\\\n", " ").splitlines()]


def test_a_step_never_prints_the_plan_or_the_apply_output_whole():
    allowed = (
        r'terraform (plan|apply) .*> "\$RUNNER_TEMP/(plan|apply)\.txt" 2>&1; then$',
        r"grep -A8 'Error:' \"\$RUNNER_TEMP/(plan|apply)\.txt\" \|\| true$",
        r"grep -E '\^\(Plan:\|No changes\)' \"\$RUNNER_TEMP/plan\.txt\"$",
        r"grep -E '\^Apply complete' \"\$RUNNER_TEMP/apply\.txt\"$",
    )
    seen = 0
    for name, document in every_workflow():
        for job_name, job in document["jobs"].items():
            for line in run_lines(job):
                if re.search(r"plan\.txt|apply\.txt|tfplan|terraform show", line) or re.search(r"terraform (plan|apply)", line):
                    seen += 1
                    assert any(re.search(pattern, line.strip()) for pattern in allowed), (name, job_name, line)
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("actions/upload-artifact@"):
                    assert not re.search(r"RUNNER_TEMP|plan|apply|tfplan", str(step["with"]["path"])), (name, job_name)
    assert seen >= 6


def test_no_job_with_an_identity_token_uses_a_cache():
    checked = 0
    for name, job_name, job in token_jobs():
        for step in job["steps"]:
            checked += 1
            assert "cache" not in step.get("uses", "").lower(), (name, job_name, step)
            assert not any("cache" in str(key).lower() for key in step.get("with", {})), (name, job_name, step)
            assert "cache" not in step.get("run", "").lower() or "cache-control" in step["run"].lower(), (name, job_name, step)
    assert checked >= 10


def test_the_pinned_download_action_names_its_release():
    lines = [line for path in sorted(WORKFLOWS.glob("*.yml")) for line in path.read_text().splitlines() if "actions/download-artifact@" in line]
    assert len(lines) == 2
    for line in lines:
        assert line.strip().endswith("actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093 # v4.3.0")
