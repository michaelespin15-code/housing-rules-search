#!/usr/bin/env bash
# Usage: scripts/smoke_lambda.sh <package.zip>
# Runs the zip in the Lambda Python image: a 400, a 503 with no AWS access, and a 200 with AWS and the model faked.
set -euo pipefail

zip_file=${1:?usage: smoke_lambda.sh <package.zip>}
image=${LAMBDA_IMAGE:-public.ecr.aws/lambda/python:3.13}
repo=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
containers=()

clean_up() {
  local status=$?
  if [ "${#containers[@]}" -gt 0 ]; then
    if [ "$status" -ne 0 ]; then
      for id in "${containers[@]}"; do echo "--- logs of $id" >&2; docker logs "$id" >&2 || true; done
    fi
    docker stop "${containers[@]}" >/dev/null || true
    docker rm "${containers[@]}" >/dev/null || true
  fi
  rm -r "$work"
}
trap clean_up EXIT

unzip -q "$zip_file" -d "$work/task"
cp "$repo/tests/lambda_smoke/fakehandler.py" "$work/task/"
chmod -R a+rX "$work/task"

start_function() {
  local id
  id=$(docker create -p 127.0.0.1::8080 -v "$work/task:/var/task:ro" \
    -e HOUSING_SEARCH_DATA=/var/task -e DAILY_LIMIT=200 -e OPENAI_KEY_PARAM=key -e SALT_PARAM=salt -e TABLE=counter \
    -e AWS_DEFAULT_REGION=us-east-1 "$image" "$1")
  containers+=("$id")
  docker start "$id" >/dev/null
}

require_running() {
  for id in "${containers[@]}"; do
    if [ "$(docker inspect -f '{{.State.Running}}' "$id")" != "true" ]; then
      echo "smoke_lambda.sh: the function in container $id stopped at start" >&2
      exit 1
    fi
  done
}

invoke() {
  local port=$1 body=$2
  curl -s -m 60 -X POST "http://127.0.0.1:$port/2015-03-31/functions/function/invocations" -d "$body"
}

event_with() {
  python3 - "$1" <<'PY'
import json
import sys

print(json.dumps({"version": "2.0", "rawPath": "/api/ask", "isBase64Encoded": False,
                  "headers": {"cloudfront-viewer-address": "203.0.113.7:51234"},
                  "requestContext": {"http": {"method": "POST", "path": "/api/ask"}},
                  "body": json.dumps({"question": sys.argv[1]})}))
PY
}

check() {
  local label=$1 expected=$2 reply=$3 found seconds=$4
  found=$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["statusCode"])' <<<"$reply")
  echo "$label: status $found, $seconds s"
  [ "$found" = "$expected" ] || { echo "$label: expected $expected" >&2; exit 1; }
}

timed() {
  local started
  started=$(date +%s.%N)
  reply=$("$@")
  elapsed=$(python3 -c "import sys; print(round($(date +%s.%N) - $started, 2))")
}

start_function housing_search.web.handler
start_function fakehandler.handler
real=${containers[0]}
fake=${containers[1]}
sleep "${SMOKE_START_WAIT:-3}"
require_running
real_port=$(docker port "$real" 8080/tcp | head -1 | sed 's/.*://')
fake_port=$(docker port "$fake" 8080/tcp | head -1 | sed 's/.*://')

echo "machine: $(docker exec "$fake" uname -m)"
docker exec -e PYTHONPATH=/var/task "$fake" /var/lang/bin/python3 -c \
  "import platform, numpy, zoneinfo; print('python', platform.python_version(), 'numpy', numpy.__version__, 'new york', zoneinfo.ZoneInfo('America/New_York'))"

timed invoke "$real_port" "$(event_with '')"
check "cold start, empty question" 400 "$reply" "$elapsed"
timed invoke "$real_port" "$(event_with 'Can my landlord keep my whole security deposit?')"
check "no AWS access" 503 "$reply" "$elapsed"
timed invoke "$fake_port" "$(event_with 'Can my landlord keep my whole security deposit?')"
check "cold start, faked model" 200 "$reply" "$elapsed"
python3 -c 'import json,sys; body=json.loads(json.loads(sys.stdin.read())["body"]); print("body status", body["status"], "sources", len(body["sources"]))' <<<"$reply"
timed invoke "$fake_port" "$(event_with 'Can my landlord keep my whole security deposit?')"
check "warm, faked model" 200 "$reply" "$elapsed"
docker logs "$real" 2>&1 | grep -E '"status"|REPORT' || true
