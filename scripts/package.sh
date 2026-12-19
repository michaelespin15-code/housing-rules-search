#!/usr/bin/env bash
# Usage: scripts/package.sh <index_dir> <out.zip>
# Lays out the Lambda zip so HOUSING_SEARCH_DATA=/var/task finds sources.json and index_0.
# PACKAGE_PLATFORM picks the numpy wheel (default manylinux2014_aarch64); PYTHON picks the pip to run.
set -euo pipefail

NUMPY_VERSION=2.2.6
TZDATA_VERSION=2026.6

index_dir=${1:?usage: package.sh <index_dir> <out.zip>}
out=${2:?usage: package.sh <index_dir> <out.zip>}
platform=${PACKAGE_PLATFORM:-manylinux2014_aarch64}
python_bin=${PYTHON:-python3}
repo=$(cd "$(dirname "$0")/.." && pwd)

for needed in chunks.jsonl vectors.npy; do
  if [ ! -f "$index_dir/$needed" ]; then
    echo "package.sh: $index_dir/$needed is missing; build the index first" >&2
    exit 1
  fi
done

if [ -d "$out" ]; then
  echo "package.sh: $out is a directory; give a file name for the zip" >&2
  exit 1
fi
if [ ! -d "$(dirname "$out")" ]; then
  echo "package.sh: the folder for $out does not exist" >&2
  exit 1
fi

work=$(mktemp -d)
trap 'rm -r "$work"' EXIT
stage=$work/stage
mkdir "$stage"

"$python_bin" -m pip install --quiet --no-deps --only-binary=:all: --target "$stage" \
  --platform "$platform" --implementation cp --python-version 3.13 --abi cp313 \
  "numpy==$NUMPY_VERSION" "tzdata==$TZDATA_VERSION"

rm -r "${stage:?}/bin"
mkdir "$stage/housing_search"
cp "$repo"/housing_search/*.py "$stage/housing_search/"
cp "$repo/sources.json" "$stage/sources.json"
mkdir "$stage/index_0"
cp "$index_dir/chunks.jsonl" "$index_dir/vectors.npy" "$stage/index_0/"
find "$stage" -name __pycache__ -type d -prune -exec rm -r {} +

"$python_bin" - "$stage" "$work/package.zip" <<'PY'
import os
import sys
import zipfile

stage, out = sys.argv[1:]
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
names = sorted(os.path.relpath(os.path.join(folder, name), stage)
               for folder, _, files in os.walk(stage) for name in files)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
    for name in names:
        entry = zipfile.ZipInfo(name, FIXED_TIME)
        entry.external_attr = 0o644 << 16
        entry.compress_type = zipfile.ZIP_DEFLATED
        with open(os.path.join(stage, name), "rb") as handle:
            archive.writestr(entry, handle.read())
PY
mv "$work/package.zip" "$out"
