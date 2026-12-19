import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "infra" / "bootstrap.sh"
REGION = "us-test-1"
EMAIL = "owner" + "@" + "example.invalid"
KEY = "sk-" + "a" * 30
BUCKET_NAME = "housing-bootstrap-statebucket-"
STUB = '''#!{python}
import json
import os
import sys

path = os.environ["STUB_SCENARIO"]
state = json.load(open(path))
args = sys.argv[1:]
STACK_GONE = "An error occurred (ValidationError) when calling the DescribeStacks operation: Stack with id housing-bootstrap does not exist"
THROTTLED = "An error occurred (ThrottlingException) when calling the operation (reached max retries: 2): Rate exceeded"


def save():
    json.dump(state, open(path, "w"))


def log(entry):
    with open(state["log"], "a") as handle:
        handle.write(json.dumps(entry) + "\\n")


def fail(text):
    sys.stderr.write(text + "\\n")
    sys.exit(255)


def option(name):
    return args[args.index(name) + 1] if name in args else ""


service, command = args[0], args[1]
if (service, command) == ("sts", "get-caller-identity"):
    if not state["signed_in"]:
        fail("Unable to locate credentials.")
    print("account")
elif (service, command) == ("iam", "list-open-id-connect-providers"):
    if state["provider_list_fails"]:
        fail(THROTTLED)
    print("\t".join(state["providers"]))
elif (service, command) == ("cloudformation", "describe-stacks"):
    query = option("--query")
    if state["unreadable"]:
        fail(THROTTLED)
    if state["status"] is None:
        fail(STACK_GONE)
    if "StackStatus" in query:
        print(state["status"])
    elif "Parameters" in query:
        if state["parameter_query_fails"]:
            fail(THROTTLED)
        print(state["current_oidc_choice"])
    else:
        value = state["outputs"][query.split("'")[1]]
        if value == "FAIL":
            fail(THROTTLED)
        print(value)
elif (service, command) == ("cloudformation", "describe-stack-events"):
    print("StateBucket\\tThe bucket could not be made")
elif (service, command) == ("cloudformation", "deploy"):
    log({{"call": "deploy", "overrides": args[args.index("--parameter-overrides") + 1:]}})
    if state["deploy_fails"]:
        state["status"] = state["status_after_failure"]
        state["unreadable"] = state["unreadable_after_failure"]
        save()
        fail("Failed to create/update the stack.")
    state["status"] = "CREATE_COMPLETE"
    save()
elif (service, command) == ("cloudformation", "delete-stack"):
    log({{"call": "delete-stack", "status": state["status"]}})
    state["status"] = "DELETE_FAILED" if state["delete_fails"] else None
    save()
elif (service, command) == ("cloudformation", "wait"):
    if state["status"] == "DELETE_FAILED":
        fail("Waiter StackDeleteComplete failed: Waiter encountered a terminal failure state")
elif (service, command) == ("ssm", "get-parameter"):
    name = option("--name")
    log({{"call": "get-parameter", "name": name}})
    if state["parameter_error"]:
        fail(THROTTLED)
    if name not in state["parameters"]:
        fail("An error occurred (ParameterNotFound) when calling the GetParameter operation: Parameter not found.")
    print(name)
elif (service, command) == ("ssm", "put-parameter"):
    name = json.load(sys.stdin)["Name"]
    log({{"call": "put-parameter", "name": name}})
    state["parameters"].append(name)
    save()
else:
    fail("stub aws does not know: " + " ".join(args))
'''


def run_script(tmp_path, answers, **changes):
    scenario = {
        "signed_in": True, "status": None, "unreadable": False, "deploy_fails": False,
        "status_after_failure": None, "unreadable_after_failure": False, "delete_fails": False,
        "parameters": [], "parameter_error": False, "log": str(tmp_path / "calls.log"),
        "provider_list_fails": False, "providers": [], "parameter_query_fails": False, "current_oidc_choice": "None",
        "outputs": {"RoleArn": "role-value", "BucketName": "bucket-value", "Region": "region-value"},
    }
    scenario.update(changes)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "aws").write_text(STUB.format(python=sys.executable))
    (bin_dir / "aws").chmod(0o755)
    (tmp_path / "scenario.json").write_text(json.dumps(scenario))
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "AWS_REGION": REGION,
        "STUB_SCENARIO": str(tmp_path / "scenario.json"),
    }
    done = subprocess.run(["bash", str(SCRIPT)], input=answers, capture_output=True, text=True, env=env, cwd=tmp_path, timeout=60)
    calls_file = tmp_path / "calls.log"
    calls = [json.loads(line) for line in calls_file.read_text().splitlines()] if calls_file.exists() else []
    final = json.loads((tmp_path / "scenario.json").read_text())
    return done, calls, final


def said(done):
    return done.stdout + done.stderr


def deletes(calls):
    return [call for call in calls if call["call"] == "delete-stack"]


def puts(calls):
    return [call["name"] for call in calls if call["call"] == "put-parameter"]


def answers(*lines):
    return "".join(line + "\n" for line in lines)


def test_a_clean_rollback_says_nothing_is_left_only_after_aws_says_the_stack_is_gone(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL), deploy_fails=True, status_after_failure="ROLLBACK_COMPLETE")
    assert done.returncode == 1
    assert len(deletes(calls)) == 1 and final["status"] is None
    assert "nothing was left behind" in said(done)
    assert puts(calls) == []


def test_a_rollback_that_cannot_be_deleted_says_the_stack_is_still_there_and_where_to_look(tmp_path):
    done, calls, final = run_script(
        tmp_path, answers("y", EMAIL), deploy_fails=True, status_after_failure="ROLLBACK_FAILED", delete_fails=True)
    text = said(done)
    assert done.returncode == 1
    assert len(deletes(calls)) == 1 and deletes(calls)[0]["status"] == "ROLLBACK_FAILED"
    assert "nothing was left behind" not in text
    assert "housing-bootstrap" in text and "DELETE_FAILED" in text and "CloudFormation" in text and REGION in text


@pytest.mark.parametrize("status", ["ROLLBACK_COMPLETE", "CREATE_FAILED", "ROLLBACK_FAILED", "REVIEW_IN_PROGRESS"])
def test_a_stack_left_by_an_earlier_failed_first_try_is_removed_before_the_next_try(tmp_path, status):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY), status=status)
    assert done.returncode == 0, said(done)
    assert [call["status"] for call in deletes(calls)] == [status]
    assert calls[[call["call"] for call in calls].index("delete-stack") + 1]["call"] == "deploy"


@pytest.mark.parametrize("status", ["ROLLBACK_FAILED", "CREATE_FAILED", "REVIEW_IN_PROGRESS"])
def test_removing_a_stack_that_did_not_roll_back_cleanly_at_the_start_says_a_bucket_may_remain(tmp_path, status):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY), status=status)
    text = said(done)
    assert done.returncode == 0, text
    assert BUCKET_NAME in text and "may" in text and "S3" in text and "Delete" in text


def test_removing_a_stack_that_rolled_back_cleanly_at_the_start_says_nothing_about_a_bucket(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY), status="ROLLBACK_COMPLETE")
    assert done.returncode == 0, said(done)
    assert BUCKET_NAME not in said(done)


@pytest.mark.parametrize("status", ["ROLLBACK_FAILED", "CREATE_FAILED", "REVIEW_IN_PROGRESS"])
def test_those_states_are_also_cleaned_up_after_a_failed_first_try_and_a_bucket_may_remain(tmp_path, status):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL), deploy_fails=True, status_after_failure=status)
    text = said(done)
    assert done.returncode == 1
    assert [call["status"] for call in deletes(calls)] == [status]
    assert "nothing was left behind" not in text
    assert BUCKET_NAME in text and "may" in text and "S3" in text and "Delete" in text and REGION in text


def test_a_failed_update_keeps_the_earlier_setup_and_says_so(tmp_path):
    done, calls, final = run_script(
        tmp_path, answers("y", EMAIL), status="CREATE_COMPLETE", deploy_fails=True, status_after_failure="UPDATE_ROLLBACK_COMPLETE")
    text = said(done)
    assert done.returncode == 1
    assert deletes(calls) == [] and final["status"] == "UPDATE_ROLLBACK_COMPLETE"
    assert "nothing was left behind" not in text
    assert "earlier" in text and "still there" in text and "unchanged" in text


@pytest.mark.parametrize("status", ["CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_IN_PROGRESS", "UPDATE_ROLLBACK_COMPLETE", "UPDATE_ROLLBACK_FAILED", "UPDATE_ROLLBACK_IN_PROGRESS"])
def test_a_working_or_updating_stack_is_never_deleted_not_before_and_not_after_a_failure(tmp_path, status):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL), status=status, deploy_fails=True, status_after_failure=status)
    assert done.returncode == 1
    assert deletes(calls) == []
    assert "nothing was left behind" not in said(done)


def test_a_stack_in_another_state_is_named_with_its_state_and_where_to_look(tmp_path):
    done, calls, final = run_script(
        tmp_path, answers("y", EMAIL), status="CREATE_COMPLETE", deploy_fails=True, status_after_failure="UPDATE_ROLLBACK_FAILED")
    text = said(done)
    assert "UPDATE_ROLLBACK_FAILED" in text and "housing-bootstrap" in text and REGION in text and "CloudFormation" in text


def test_a_status_that_cannot_be_read_is_never_reported_as_nothing_left(tmp_path):
    done, calls, final = run_script(
        tmp_path, answers("y", EMAIL), deploy_fails=True, status_after_failure="ROLLBACK_COMPLETE", unreadable_after_failure=True)
    text = said(done)
    assert done.returncode == 1
    assert "nothing was left behind" not in text
    assert deletes(calls) == []
    assert "could not read" in text and "housing-bootstrap" in text and "CloudFormation" in text and REGION in text


def test_a_status_that_cannot_be_read_before_the_first_try_stops_the_script(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL), unreadable=True)
    assert done.returncode == 1
    assert [call["call"] for call in calls] == []
    assert "could not read" in said(done)


def test_a_full_run_stores_the_key_and_the_salt_and_prints_the_three_values(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY))
    assert done.returncode == 0, said(done)
    assert puts(calls) == ["/housing-search/openai-key", "/housing-search/salt"]
    assert KEY not in said(done) and EMAIL not in said(done).replace("Email address", "")
    for value in ("role-value", "bucket-value", "region-value"):
        assert value in done.stdout


def test_stored_values_are_left_alone_on_a_second_run(tmp_path):
    done, calls, final = run_script(
        tmp_path, answers("y", EMAIL), status="CREATE_COMPLETE", parameters=["/housing-search/openai-key", "/housing-search/salt"])
    assert done.returncode == 0, said(done)
    assert puts(calls) == []


def test_only_a_missing_parameter_counts_as_absent_so_a_throttled_read_never_replaces_the_salt(tmp_path):
    done, calls, final = run_script(
        tmp_path, answers("y", EMAIL, KEY), status="CREATE_COMPLETE", parameters=["/housing-search/salt"], parameter_error=True)
    assert done.returncode == 1
    assert puts(calls) == []
    assert "/housing-search/openai-key" in said(done) and "stored" in said(done)


def test_the_region_is_shown_before_anything_is_asked_and_no_means_no_changes(tmp_path):
    done, calls, final = run_script(tmp_path, answers("n"))
    text = said(done)
    assert done.returncode == 1
    assert REGION in text and "same Region" in text and "(y/n)" in text
    assert text.index(REGION) < text.index("(y/n)")
    assert "Email address" not in text
    assert [call["call"] for call in calls] == []


def test_yes_goes_on_to_ask_for_the_address(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY))
    assert "Email address" in said(done) and "deploy" in [call["call"] for call in calls]


def test_a_shell_that_is_not_signed_in_stops_before_asking_anything(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL), signed_in=False)
    assert done.returncode == 1 and "not signed in" in said(done)
    assert "(y/n)" not in said(done)



def deploy_overrides(calls):
    return [call["overrides"] for call in calls if call["call"] == "deploy"]


def test_a_stack_that_reports_its_sign_in_choice_keeps_it(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY), status="CREATE_COMPLETE", current_oidc_choice="true")
    assert done.returncode == 0, said(done)
    assert deploy_overrides(calls)[0][-1] == "CreateOidcProvider=true"


def test_a_throttled_read_of_a_working_stack_never_becomes_no_sign_in_provider(tmp_path):
    done, calls, final = run_script(
        tmp_path, answers("y", EMAIL, KEY), status="CREATE_COMPLETE", current_oidc_choice="true",
        parameter_query_fails=True, providers=["arn:aws:iam::1:oidc-provider/token.actions.githubusercontent.com"])
    assert done.returncode == 1
    assert [call["call"] for call in calls] == []
    assert "stack" in said(done) and "nothing" in said(done)


def test_a_provider_list_that_cannot_be_read_stops_with_nothing_changed(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY), provider_list_fails=True)
    assert done.returncode == 1
    assert [call["call"] for call in calls] == []
    assert "sign-in provider" in said(done) and "nothing" in said(done)


def test_an_existing_github_provider_is_reused_and_a_missing_one_is_made(tmp_path):
    provider = "arn:aws:iam::1:oidc-provider/token.actions.githubusercontent.com"
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY), providers=[provider])
    assert deploy_overrides(calls)[0][-1] == "CreateOidcProvider=false"
    other = tmp_path / "again"
    other.mkdir()
    done, calls, final = run_script(other, answers("y", EMAIL, KEY))
    assert deploy_overrides(calls)[0][-1] == "CreateOidcProvider=true"


@pytest.mark.parametrize("missing", [["RoleArn"], ["BucketName"], ["Region"], ["RoleArn", "Region"]])
@pytest.mark.parametrize("how", ["FAIL", "None", ""])
def test_an_output_that_cannot_be_read_or_is_blank_never_ends_in_done(tmp_path, missing, how):
    outputs = {"RoleArn": "role-value", "BucketName": "bucket-value", "Region": "region-value"}
    outputs.update({name: how for name in missing})
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY), outputs=outputs)
    text = said(done)
    assert done.returncode == 1
    assert "Done" not in text
    for name in missing:
        assert name in text
    assert "setup itself finished" in text and "CloudFormation" in text and "Outputs" in text
    assert puts(calls) == ["/housing-search/openai-key", "/housing-search/salt"]


def test_the_final_message_says_where_to_set_the_three_values_and_which_is_the_secret(tmp_path):
    done, calls, final = run_script(tmp_path, answers("y", EMAIL, KEY))
    text = done.stdout
    assert "Send these" not in text
    assert "GitHub" in text and "Settings" in text and "Secrets and variables" in text and "Actions" in text
    assert text.index("AWS_ROLE_ARN") < text.index("secret") < text.index("AWS_BUCKET")


def test_another_region_is_said_to_fail_not_to_make_a_second_copy(tmp_path):
    done, calls, final = run_script(tmp_path, answers("n"))
    text = said(done)
    assert "second copy" not in text
    assert "fails" in text and "names" in text and "account" in text
