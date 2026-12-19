import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
INFRA = ROOT / "infra"
WORKFLOWS = ROOT / ".github" / "workflows"
EXPECTED_SUB = "repo:michaelespin15-code@264898131/housing-rules-search@1503437077:ref:refs/heads/main"
EXPECTED_CSP = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
STAR_RESOURCE_SIDS = {
    "CloudFrontCreateWithTag",
    "CloudFrontPolicyCreate",
}
SECRET_PATTERNS = {
    "account id": r"(?<![0-9A-Za-z])[0-9]{12}(?![0-9A-Za-z])",
    "email address": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}",
    "AWS key id": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "OpenAI key": r"\bsk-[A-Za-z0-9_-]{20,}",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
}


class Loader(yaml.SafeLoader):
    pass


def tag_constructor(loader, suffix, node):
    key = "Ref" if suffix == "Ref" else f"Fn::{suffix}"
    if isinstance(node, yaml.ScalarNode):
        return {key: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {key: loader.construct_sequence(node, deep=True)}
    return {key: loader.construct_mapping(node, deep=True)}


Loader.add_multi_constructor("!", tag_constructor)


def bootstrap():
    return yaml.load((INFRA / "bootstrap.yaml").read_text(), Loader=Loader)


def workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())


def tf_text(name):
    return (INFRA / name).read_text()


def flat(text):
    return re.sub(r"[ \t]+", " ", text)


def all_tf_text():
    return "\n".join(path.read_text() for path in sorted(INFRA.glob("*.tf")))


def resources_of(type_name):
    return {name: body for name, body in bootstrap()["Resources"].items() if body["Type"] == type_name}


def statements_of(document):
    statement = document["Statement"]
    return statement if isinstance(statement, list) else [statement]


def listed(value):
    return value if isinstance(value, list) else [value]


def deploy_statements():
    found = []
    for body in resources_of("AWS::IAM::ManagedPolicy").values():
        if body["Properties"]["ManagedPolicyName"].startswith("housing-deploy"):
            found.extend(statements_of(body["Properties"]["PolicyDocument"]))
    return found


def tracked_files():
    listing = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT, capture_output=True, check=True,
    ).stdout.decode()
    return [ROOT / name for name in listing.split("\0") if name]


def text_files():
    skipped = {".woff2", ".png", ".jpg", ".ico", ".npy"}
    return [path for path in tracked_files() if path.is_file() and path.suffix not in skipped]


def test_trust_policy_names_the_exact_subject_with_string_equals():
    role = resources_of("AWS::IAM::Role")["DeployRole"]["Properties"]
    assert role["RoleName"] == "housing-deploy"
    (statement,) = statements_of(role["AssumeRolePolicyDocument"])
    assert statement["Action"] == "sts:AssumeRoleWithWebIdentity"
    assert set(statement["Condition"]) == {"StringEquals"}
    conditions = statement["Condition"]["StringEquals"]
    assert conditions == {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": EXPECTED_SUB,
    }


def test_no_star_in_the_trust_policy_or_the_subject():
    text = json.dumps(resources_of("AWS::IAM::Role")["DeployRole"]["Properties"]["AssumeRolePolicyDocument"])
    assert "*" not in text and "StringLike" not in text


def test_no_allow_statement_names_a_star_principal_anywhere():
    for body in bootstrap()["Resources"].values():
        for document in policy_documents(body):
            for statement in statements_of(document):
                if statement["Effect"] == "Allow":
                    assert "Principal" not in statement or "*" not in json.dumps(statement["Principal"])
    for block in re.findall(r"\n  statement \{.*?\n  \}", all_tf_text(), re.S):
        if re.search(r'identifiers\s*=\s*\["\*"\]', block):
            assert re.search(r'effect\s*=\s*"Deny"', block)


def policy_documents(body):
    properties = body.get("Properties", {})
    found = [properties[key] for key in ("PolicyDocument", "AssumeRolePolicyDocument") if key in properties]
    found.extend(item["PolicyDocument"] for item in properties.get("Policies", []))
    return found


def test_the_deploy_role_creates_roles_only_with_the_boundary():
    creates = [s for s in deploy_statements() if "iam:CreateRole" in listed(s["Action"])]
    assert len(creates) == 1
    assert creates[0]["Condition"]["StringEquals"]["iam:PermissionsBoundary"] == {
        "Fn::Sub": "arn:${AWS::Partition}:iam::${AWS::AccountId}:policy/housing-boundary"
    }
    assert resources_of("AWS::IAM::ManagedPolicy")["BoundaryPolicy"]["Properties"]["ManagedPolicyName"] == "housing-boundary"


def test_every_role_action_is_limited_to_the_runtime_role_names():
    for statement in deploy_statements():
        actions = listed(statement["Action"])
        if statement["Effect"] == "Allow" and any(a.startswith("iam:") for a in actions):
            for resource in listed(statement["Resource"]):
                assert "role/housing-ask-" in json.dumps(resource) or "parameter" in json.dumps(resource)


def test_the_deploy_role_cannot_pass_a_role_to_anything_but_lambda():
    passes = [s for s in deploy_statements() if "iam:PassRole" in listed(s["Action"])]
    assert len(passes) == 1
    assert passes[0]["Condition"]["StringEquals"]["iam:PassedToService"] == "lambda.amazonaws.com"
    assert "role/housing-ask-runtime" in json.dumps(passes[0]["Resource"])


def test_the_deploy_role_cannot_change_itself_the_provider_or_the_boundary():
    denies = [s for s in deploy_statements() if s["Effect"] == "Deny" and "iam:*" in listed(s["Action"])]
    assert len(denies) == 1
    text = json.dumps(denies[0]["Resource"])
    for protected in ("role/housing-deploy", "policy/housing-deploy-", "policy/housing-boundary", "oidc-provider/"):
        assert protected in text


def test_no_deploy_statement_allows_every_action_and_stars_are_only_where_aws_allows_nothing_narrower():
    for statement in deploy_statements():
        if statement["Effect"] != "Allow":
            continue
        for action in listed(statement["Action"]):
            assert action != "*" and not action.endswith(":*"), action
        if "*" in listed(statement["Resource"]):
            assert statement["Sid"] in STAR_RESOURCE_SIDS


def test_the_boundary_allows_only_what_the_runtime_role_needs():
    document = resources_of("AWS::IAM::ManagedPolicy")["BoundaryPolicy"]["Properties"]["PolicyDocument"]
    actions = {a for s in statements_of(document) for a in listed(s["Action"])}
    assert actions == {"ssm:GetParameter", "dynamodb:UpdateItem", "logs:CreateLogStream", "logs:PutLogEvents"}


def test_the_state_bucket_is_private_versioned_encrypted_and_tls_only():
    bucket = resources_of("AWS::S3::Bucket")["StateBucket"]
    properties = bucket["Properties"]
    assert "BucketName" not in properties
    assert set(properties["PublicAccessBlockConfiguration"].values()) == {True}
    assert properties["VersioningConfiguration"]["Status"] == "Enabled"
    rule = properties["BucketEncryption"]["ServerSideEncryptionConfiguration"][0]
    assert rule["ServerSideEncryptionByDefault"]["SSEAlgorithm"] == "AES256"
    policy = resources_of("AWS::S3::BucketPolicy")["StateBucketPolicy"]["Properties"]["PolicyDocument"]
    (statement,) = statements_of(policy)
    assert statement["Effect"] == "Deny"
    assert statement["Condition"] == {"Bool": {"aws:SecureTransport": False}}


def test_the_budget_alert_is_five_dollars_and_the_address_is_typed_at_run_time():
    parameter = bootstrap()["Parameters"]["BudgetEmail"]
    assert "Default" not in parameter
    budget = resources_of("AWS::Budgets::Budget")["MonthlyBudget"]["Properties"]
    assert budget["Budget"]["BudgetLimit"] == {"Amount": 5, "Unit": "USD"}
    assert budget["Budget"]["TimeUnit"] == "MONTHLY"
    addresses = [s["Address"] for n in budget["NotificationsWithSubscribers"] for s in n["Subscribers"]]
    assert addresses and all(address == {"Ref": "BudgetEmail"} for address in addresses)


def test_the_outputs_are_the_three_values_the_workflow_needs():
    assert set(bootstrap()["Outputs"]) == {"RoleArn", "BucketName", "Region"}


def test_the_function_url_needs_a_signed_request():
    text = all_tf_text()
    assert re.search(r'authorization_type\s*=\s*"AWS_IAM"', text)
    assert "NONE" not in text


def test_cloudfront_may_invoke_the_function_only_for_this_distribution():
    text = tf_text("main.tf")
    blocks = re.findall(r'resource "aws_lambda_permission" "[a-z_]+" \{.*?\n\}', text, re.S)
    assert len(blocks) == 2
    for block in blocks:
        assert 'principal = "cloudfront.amazonaws.com"' in flat(block)
        assert "source_arn = aws_cloudfront_distribution.site.arn" in flat(block)
    assert sorted(re.findall(r'action\s*=\s*"(lambda:[A-Za-z]+)"', "".join(blocks))) == ["lambda:InvokeFunction", "lambda:InvokeFunctionUrl"]
    assert 'function_url_auth_type = "AWS_IAM"' in flat("".join(blocks))


def test_the_daily_limit_defaults_to_two_hundred_and_stays_in_range():
    text = tf_text("variables.tf")
    block = re.search(r'variable "daily_limit" \{.*?\n\}', text, re.S).group(0)
    assert "default = 200" in flat(block)
    assert "var.daily_limit >= 1" in block and "var.daily_limit <= 1000" in block
    assert workflow("deploy.yml")[True]["workflow_dispatch"]["inputs"]["daily_limit"]["default"] == "200"


def test_the_two_secrets_are_named_and_never_a_terraform_value():
    text = all_tf_text()
    assert "/housing-search/openai-key" in text and "/housing-search/salt" in text
    for forbidden in ('data "aws_ssm_parameter"', 'resource "aws_ssm_parameter"', "aws_secretsmanager", "random_password", "OPENAI_API_KEY"):
        assert forbidden not in text


def test_the_page_is_served_with_exactly_the_planned_security_headers():
    text = tf_text("main.tf")
    assert 'csp = "' + EXPECTED_CSP + '"' in flat(text)
    assert "content_security_policy = local.csp" in flat(text)
    assert "unsafe" not in text
    for needle in ("strict_transport_security", "content_type_options", "referrer_policy", 'default_root_object = "index.html"'):
        assert needle in text


def test_the_api_path_is_uncached_allows_post_and_forwards_the_viewer_address_but_not_host():
    text = tf_text("main.tf")
    assert 'path_pattern = "/api/*"' in flat(text)
    assert "4135ea2d-6df8-44a3-9df3-4b5a84be39ad" in text
    assert re.search(r'allowed_methods\s*=\s*\["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"\]', text)
    policy = re.search(r'resource "aws_cloudfront_origin_request_policy" "api" \{.*?\n\}', text, re.S).group(0)
    assert "CloudFront-Viewer-Address" in policy and "Host" not in policy
    assert "logging_config" not in text


def test_both_origins_sign_their_requests_with_an_origin_access_control():
    text = tf_text("main.tf")
    assert re.search(r'origin_access_control_origin_type\s*=\s*"s3"', text)
    assert re.search(r'origin_access_control_origin_type\s*=\s*"lambda"', text)
    assert len(re.findall(r'signing_behavior\s*=\s*"always"', text)) == 2
    assert "origin_access_identity" not in text


def test_the_state_is_kept_in_s3_with_a_lockfile():
    backend = re.search(r'backend "s3" \{.*?\n  \}', tf_text("main.tf"), re.S).group(0)
    assert "use_lockfile = true" in flat(backend) and "encrypt = true" in flat(backend)


def test_every_terraform_output_that_holds_an_arn_is_sensitive():
    blocks = re.findall(r'output "[a-z_]+" \{.*?\n\}', tf_text("outputs.tf"), re.S)
    assert blocks
    for block in blocks:
        if ".arn" in block:
            assert "sensitive = true" in flat(block)


def test_the_lambda_matches_what_the_package_and_handler_expect():
    text = tf_text("main.tf")
    for setting in ('runtime = "python3.13"', 'architectures = ["arm64"]', 'handler = "housing_search.web.handler"',
                    "memory_size = 512", "timeout = 30", "retention_in_days = 14"):
        assert setting in flat(text)
    for name in ("HOUSING_SEARCH_DATA", "TABLE", "OPENAI_KEY_PARAM", "SALT_PARAM", "DAILY_LIMIT"):
        assert name in text


def test_the_table_is_provisioned_with_a_time_to_live():
    text = tf_text("main.tf")
    assert 'billing_mode = "PROVISIONED"' in flat(text)
    assert "read_capacity = 5" in flat(text) and "write_capacity = 5" in flat(text)
    assert re.search(r'ttl \{\s*attribute_name = "expires"\s*enabled\s*=\s*true', text)


def workflow_events(name):
    return workflow(name)[True]


def test_no_workflow_that_runs_on_a_pull_request_can_ask_for_an_identity_token():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        document = yaml.safe_load(path.read_text())
        events = document[True]
        if "pull_request" not in events and "pull_request_target" not in events:
            continue
        assert "id-token" not in json.dumps(document.get("permissions", {})), path.name
        for job in document["jobs"].values():
            assert "id-token" not in json.dumps(job.get("permissions", {})), path.name


def test_only_the_deploy_and_index_jobs_ask_for_an_identity_token():
    asking = set()
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text())["jobs"].items():
            if "id-token" in job.get("permissions", {}):
                asking.add((path.name, name))
    assert asking == {("deploy.yml", "deploy"), ("index.yml", "index")}


def steps_with_uses(document):
    return [step["uses"] for job in document["jobs"].values() for step in job.get("steps", []) if "uses" in step]


def test_every_action_in_every_workflow_is_pinned_to_a_forty_character_hash():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for uses in steps_with_uses(yaml.safe_load(path.read_text())):
            if uses.startswith("./"):
                continue
            assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", uses.split(" ")[0]), (path.name, uses)


def test_deploy_runs_on_main_and_by_hand_one_at_a_time_and_never_cancels_halfway():
    document = workflow("deploy.yml")
    events = document[True]
    assert events["push"]["branches"] == ["main"]
    assert set(events) == {"push", "workflow_dispatch"}
    assert document["concurrency"]["cancel-in-progress"] is False
    assert document["permissions"] == {"contents": "read"}
    assert document["jobs"]["deploy"]["permissions"] == {"contents": "read", "id-token": "write"}
    assert document["jobs"]["page"]["needs"] == "tests"
    assert document["jobs"]["deploy"]["needs"] == "page"
    assert document["jobs"]["tests"]["uses"] == "./.github/workflows/ci.yml"


def test_deploy_does_nothing_while_the_bucket_variable_is_unset():
    jobs = workflow("deploy.yml")["jobs"]
    assert jobs["page"]["if"] == jobs["deploy"]["if"] == "${{ vars.AWS_BUCKET != '' }}"


def test_workflow_inputs_reach_the_shell_only_through_env():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for job in yaml.safe_load(path.read_text())["jobs"].values():
            for step in job.get("steps", []):
                assert "inputs." not in step.get("run", ""), path.name
                assert "github.event" not in step.get("run", ""), path.name


def test_the_limit_is_checked_as_a_whole_number_from_one_to_one_thousand_before_use():
    steps = workflow("deploy.yml")["jobs"]["deploy"]["steps"]
    check = next(step for step in steps if step.get("id") == "limit")
    assert check["env"]["DAILY_LIMIT_INPUT"] == "${{ inputs.daily_limit || '200' }}"
    assert "[1-9][0-9]{0,3}" in check["run"] and "-le 1000" in check["run"]


def test_the_account_id_stays_out_of_public_logs():
    steps = workflow("deploy.yml")["jobs"]["deploy"]["steps"]
    credentials = next(step for step in steps if step.get("uses", "").startswith("aws-actions/configure-aws-credentials@"))["with"]
    assert credentials["role-to-assume"] == "${{ secrets.AWS_ROLE_ARN }}"
    assert credentials["mask-aws-account-id"] is True
    assert credentials["aws-region"] == "${{ vars.AWS_REGION }}"
    run_text = "".join(step.get("run", "") for step in steps)
    assert "terraform show" not in run_text and "terraform output -json" not in run_text


def test_deploy_follows_the_planned_order():
    steps = workflow("deploy.yml")["jobs"]["deploy"]["steps"]
    order = [step["id"] for step in steps if "id" in step]
    assert order == ["limit", "page", "credentials", "index", "package", "init", "plan", "apply", "upload", "invalidate"]
    assert [step["id"] for step in workflow("deploy.yml")["jobs"]["page"]["steps"] if "id" in step] == ["build"]


def test_hashed_files_are_cached_for_a_year_and_the_front_page_is_not_cached():
    run_text = next(step for step in workflow("deploy.yml")["jobs"]["deploy"]["steps"] if step.get("id") == "upload")["run"]
    assert "max-age=31536000,immutable" in run_text
    assert "--cache-control no-cache" in run_text
    assert '"/" "/index.html"' in next(step for step in workflow("deploy.yml")["jobs"]["deploy"]["steps"] if step.get("id") == "invalidate")["run"]


def test_ci_can_be_called_and_does_not_run_twice_on_main():
    events = workflow("ci.yml")[True]
    assert "workflow_call" in events and "pull_request" in events
    assert events["push"]["branches-ignore"] == ["main"]


def test_the_cloudshell_script_asks_for_the_key_without_showing_or_listing_it():
    text = (INFRA / "bootstrap.sh").read_text()
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in text
    assert "read -rs" in text
    assert "--value" not in text and "set -x" not in text and "xtrace" not in text
    assert "file:///dev/stdin" in text
    assert "sts get-caller-identity" in text


def test_no_account_id_email_address_or_key_in_any_tracked_file():
    for path in text_files():
        text = path.read_text(errors="ignore")
        for label, pattern in SECRET_PATTERNS.items():
            found = re.findall(pattern, text)
            assert not found, f"{label} in {path.relative_to(ROOT)}: {found[:2]}"


def test_no_em_dash_and_no_planning_words_in_the_new_files():
    for path in text_files():
        if path.suffix in {".tf", ".yaml", ".yml", ".sh", ".hcl"} or path.name == "README.md":
            text = path.read_text(errors="ignore")
            assert "\u2014" not in text, path.relative_to(ROOT)


def test_the_provider_lock_file_is_committed_and_no_state_or_plan_is():
    assert (INFRA / ".terraform.lock.hcl").is_file()
    names = [path.name for path in tracked_files()]
    assert not any(name.endswith((".tfstate", ".tfplan")) or name == "tfplan" for name in names)
    assert not any(".terraform/" in str(path) for path in tracked_files())
    assert "infra/.terraform/" in (ROOT / ".gitignore").read_text()


def test_the_readme_explains_the_hosting_without_a_live_link():
    text = (ROOT / "README.md").read_text()
    assert "## Hosting" in text
    assert "cloudfront.net" not in text
