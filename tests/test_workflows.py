from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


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


def test_the_role_is_a_secret_and_the_account_id_is_masked():
    credentials = steps_using(load("index.yml")["jobs"]["index"], "aws-actions/configure-aws-credentials@")[0]["with"]
    assert credentials["role-to-assume"] == "${{ secrets.AWS_ROLE_ARN }}"
    assert credentials["mask-aws-account-id"] is True


def test_the_embedding_job_installs_numpy_without_the_pdf_reader():
    commands = " ".join(step.get("run", "") for step in load("index.yml")["jobs"]["index"]["steps"])
    assert "--no-deps" in commands and "numpy" in commands and "pypdf" not in commands


def test_every_action_is_pinned_to_a_full_commit_hash():
    for name in ("ci.yml", "index.yml"):
        for job in load(name)["jobs"].values():
            for step in job["steps"]:
                if "uses" in step:
                    assert len(step["uses"].split("@")[1]) == 40, step["uses"]
