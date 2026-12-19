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

stack_status() {
  aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].StackStatus' --output text 2>/dev/null || true
}

remove_failed_leftover() {
  case "$(stack_status)" in
    ROLLBACK_COMPLETE | CREATE_FAILED)
      aws cloudformation delete-stack --stack-name "$STACK"
      aws cloudformation wait stack-delete-complete --stack-name "$STACK"
      ;;
  esac
}

github_provider_exists() {
  aws iam list-open-id-connect-providers --query 'OpenIDConnectProviderList[].Arn' --output text | tr '\t' '\n' | grep -q "/${GITHUB_HOST}\$"
}

oidc_choice() {
  local current
  current=$(aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Parameters[?ParameterKey=='CreateOidcProvider'].ParameterValue" --output text 2>/dev/null || true)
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
    stop "nothing was left behind from this attempt. Fix the reason above and run this again."
  fi
}

stack_output() {
  aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

parameter_exists() {
  aws ssm get-parameter --name "$1" >/dev/null 2>&1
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

print_results() {
  say ""
  say "Done. Send these three values back:"
  say "  AWS_ROLE_ARN  $(stack_output RoleArn)"
  say "                This one is the secret. It holds your account number. Keep it out of anything public."
  say "  AWS_BUCKET    $(stack_output BucketName)"
  say "  AWS_REGION    $(stack_output Region)"
}

main() {
  local email provider
  need_sign_in
  printf 'Email address for the monthly cost alert. It is typed here and never saved in the repository: ' >&2
  read -r email
  remove_failed_leftover
  provider=$(oidc_choice)
  make_stack "$email" "$provider"
  store_key
  store_salt
  print_results
}

main "$@"
