#!/usr/bin/env bash
# Usage: bash infra/bootstrap.sh
# Run once in AWS CloudShell from a copy of this repository. Safe to run again.
# Makes the bootstrap stack, then stores the OpenAI key and a random salt in Parameter Store.
set -euo pipefail
umask 077

STACK=housing-bootstrap
KEY_PARAM=/housing-search/openai-key
SALT_PARAM=/housing-search/salt
GITHUB_HOST=token.actions.githubusercontent.com
here=$(cd "$(dirname "$0")" && pwd)

say() { printf '%s\n' "$*"; }

stop() {
  printf 'Stopped: %s\n' "$*" >&2
  exit 1
}

need_sign_in() {
  if ! aws sts get-caller-identity --query Account --output text >/dev/null 2>&1; then
    stop "this shell is not signed in to AWS. Open CloudShell from the AWS console while signed in, then run this again."
  fi
  if [ -z "${AWS_REGION:-${AWS_DEFAULT_REGION:-}}" ]; then
    stop "no AWS Region is set. Pick a Region in the console, open CloudShell there, then run this again."
  fi
}

region() {
  say "${AWS_REGION:-${AWS_DEFAULT_REGION:-}}"
}

# Prints the stack status, ABSENT when AWS says the stack does not exist, UNREADABLE for any other answer.
stack_status() {
  local reply
  if reply=$(aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].StackStatus' --output text 2>&1); then
    say "$reply"
  elif [[ "$reply" == *ValidationError* && "$reply" == *"does not exist"* ]]; then
    say ABSENT
  else
    say UNREADABLE
  fi
}

# Only a stack that never finished its first make can be removed. A working or updating stack is never touched.
# REMOVED_STATUS names the state the removed stack was in, empty when nothing was removed.
REMOVED_STATUS=
remove_failed_leftover() {
  local status
  REMOVED_STATUS=
  status=$(stack_status)
  case "$status" in
    ROLLBACK_COMPLETE | ROLLBACK_FAILED | CREATE_FAILED | REVIEW_IN_PROGRESS)
      aws cloudformation delete-stack --stack-name "$STACK" || true
      aws cloudformation wait stack-delete-complete --stack-name "$STACK" || true
      REMOVED_STATUS=$status
      ;;
  esac
}

# The state bucket is kept when its stack is deleted, so only a clean automatic rollback is known to leave none.
a_bucket_may_remain() {
  [ -n "$REMOVED_STATUS" ] && [ "$REMOVED_STATUS" != ROLLBACK_COMPLETE ]
}

say_a_bucket_may_remain() {
  say "The stack was removed, but AWS keeps the state bucket when it removes a stack that did not roll back cleanly. An empty bucket named ${STACK}-statebucket- followed by random letters may be left in S3. It costs nothing, and this script does not need it. In the S3 list its Region column says $(region)." >&2
  say "To remove it, open S3 in the AWS console, search for ${STACK}-statebucket, select it, choose Delete, and type its name to confirm. If AWS says it is not empty, choose Empty first." >&2
}

where_to_look() {
  say "To see it, open CloudFormation in the AWS console, check that the Region at the top right is $(region), and open the stack named $STACK. Its Events tab says what went wrong." >&2
}

say_what_is_left() {
  local status
  status=$(stack_status)
  case "$status" in
    ABSENT)
      if a_bucket_may_remain; then
        say_a_bucket_may_remain
        stop "fix the reason above and run this again."
      fi
      stop "nothing was left behind from this attempt. Fix the reason above and run this again."
      ;;
    UPDATE_ROLLBACK_COMPLETE)
      say "The change did not go through. Your earlier setup is still there and unchanged." >&2
      where_to_look
      stop "fix the reason above and run this again."
      ;;
    UNREADABLE)
      say "AWS could not read the stack status just now, so this script could not read what is left. The stack $STACK may still be there." >&2
      where_to_look
      stop "check that page before you run this again."
      ;;
    *)
      say "The stack $STACK is still there, in the state $status." >&2
      where_to_look
      stop "look at that page before you run this again."
      ;;
  esac
}

github_provider_exists() {
  local providers
  if ! providers=$(aws iam list-open-id-connect-providers --query 'OpenIDConnectProviderList[].Arn' --output text 2>&1); then
    stop "AWS would not list the sign-in providers in this account just now, so nothing was made or changed. Run this again in a minute."
  fi
  printf '%s\n' "$providers" | tr '\t' '\n' | grep -q "/${GITHUB_HOST}\$"
}

# Prints the sign-in choice the stack already holds, nothing when the stack is gone. Any other answer stops the script.
current_oidc_choice() {
  local reply
  if reply=$(aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Parameters[?ParameterKey=='CreateOidcProvider'].ParameterValue" --output text 2>&1); then
    say "$reply"
  elif [[ "$reply" == *ValidationError* && "$reply" == *"does not exist"* ]]; then
    say ""
  else
    stop "AWS would not say what the stack $STACK already holds, so nothing was made or changed. Run this again in a minute."
  fi
}

oidc_choice() {
  local current
  current=$(current_oidc_choice) || exit 1
  if [ -n "$current" ] && [ "$current" != "None" ]; then
    say "$current"
  elif github_provider_exists; then
    say false
  else
    say true
  fi
}

explain_failure() {
  local failed
  failed=$(aws cloudformation describe-stack-events --stack-name "$STACK" \
    --query "StackEvents[?contains(ResourceStatus, 'FAILED')].[LogicalResourceId, ResourceStatusReason]" --output text 2>/dev/null || true)
  if printf '%s\n' "$failed" | grep -q '^GithubProvider'; then
    say "AWS would not create the GitHub sign-in provider in this account. This is the reason it gave:" >&2
  else
    say "AWS could not finish making the stack. This is the reason it gave:" >&2
  fi
  printf '%s\n' "$failed" >&2
}

make_stack() {
  local email=$1 provider=$2
  if ! aws cloudformation deploy --stack-name "$STACK" --template-file "$here/bootstrap.yaml" \
    --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset \
    --parameter-overrides "BudgetEmail=$email" "CreateOidcProvider=$provider" >/dev/null; then
    explain_failure
    remove_failed_leftover
    say_what_is_left
  fi
}

# Prints the output value, or nothing when AWS would not give it or it is blank or None.
stack_output() {
  local value
  if value=$(aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null) && [ "$value" != None ]; then
    say "$value"
  fi
}

parameter_exists() {
  local reply
  if reply=$(aws ssm get-parameter --name "$1" --query Parameter.Name --output text 2>&1); then
    return 0
  fi
  if [[ "$reply" == *ParameterNotFound* ]]; then
    return 1
  fi
  stop "AWS would not say whether $1 is already stored, so nothing was stored or replaced. Run this again in a minute."
}

store_secure_string() {
  aws ssm put-parameter --cli-input-json file:///dev/stdin --query Version --output text >/dev/null \
    <<<"{\"Name\":\"$1\",\"Value\":\"$2\",\"Type\":\"SecureString\",\"Overwrite\":true}"
}

store_key() {
  local key
  if parameter_exists "$KEY_PARAM" && [ "${REPLACE_KEY:-no}" != "yes" ]; then
    say "The OpenAI key is already stored. Leaving it alone. To replace it, run: REPLACE_KEY=yes bash infra/bootstrap.sh"
    return
  fi
  printf 'Paste the OpenAI key. Nothing shows while you type. Press Enter when done: ' >&2
  read -rs key
  printf '\n' >&2
  if ! [[ "$key" =~ ^[A-Za-z0-9_-]{20,}$ ]]; then
    stop "that does not look like an OpenAI key. The key was not saved."
  fi
  store_secure_string "$KEY_PARAM" "$key"
  say "The OpenAI key is stored."
}

store_salt() {
  if parameter_exists "$SALT_PARAM"; then
    say "The salt is already stored. Leaving it alone."
    return
  fi
  store_secure_string "$SALT_PARAM" "$(openssl rand -hex 32)"
  say "A random salt is stored."
}

say_values_missing() {
  say "" >&2
  say "The setup itself finished: the stack exists and the key and salt are stored." >&2
  say "But AWS did not give back: $*. Open CloudFormation in the AWS console, check that the Region at the top right is $(region), open the stack named $STACK, and read these on its Outputs tab." >&2
  say "Then set all three values in the GitHub repository settings, as the README says. Running this script again is safe." >&2
}

print_results() {
  local role bucket region missing=()
  role=$(stack_output RoleArn)
  bucket=$(stack_output BucketName)
  region=$(stack_output Region)
  [ -n "$role" ] || missing+=(RoleArn)
  [ -n "$bucket" ] || missing+=(BucketName)
  [ -n "$region" ] || missing+=(Region)
  if [ "${#missing[@]}" -gt 0 ]; then
    say_values_missing "${missing[*]}"
    exit 1
  fi
  say ""
  say "Done. Now set these three values in the GitHub repository settings (Settings, then Secrets and variables, then Actions):"
  say "  AWS_ROLE_ARN  $role"
  say "                Add this one as a secret. It holds your account number. Keep it out of anything public."
  say "  AWS_BUCKET    $bucket"
  say "  AWS_REGION    $region"
  say "                Add these two as variables."
}

confirm_region() {
  local answer
  printf 'This will set up AWS in the Region %s. Every later run must use this same Region. In another Region this script fails, because the role and policy names are fixed for the whole account. Go on? (y/n): ' "$(region)" >&2
  read -r answer
  case "$answer" in
    y | Y | yes | YES) ;;
    *) stop "nothing was changed." ;;
  esac
}

stop_if_stack_unreadable() {
  if [ "$(stack_status)" = UNREADABLE ]; then
    stop "AWS could not read the stack status just now, so this script could not tell whether an earlier try left anything. Run this again in a minute."
  fi
}

main() {
  local email provider
  need_sign_in
  confirm_region
  stop_if_stack_unreadable
  printf 'Email address for the monthly cost alert. It is typed here and never saved in the repository: ' >&2
  read -r email
  remove_failed_leftover
  if a_bucket_may_remain && [ "$(stack_status)" = ABSENT ]; then
    say_a_bucket_may_remain
  fi
  provider=$(oidc_choice)
  make_stack "$email" "$provider"
  store_key
  store_salt
  print_results
}

main "$@"
