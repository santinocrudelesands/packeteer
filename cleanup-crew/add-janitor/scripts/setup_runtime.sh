#!/usr/bin/env sh
set -eu

if ! command -v python3 >/dev/null 2>&1; then
  echo 'python3 is required inside Gondolin' >&2
  exit 1
fi

if python3 -c 'import neo4j' >/dev/null 2>&1; then
  echo 'Neo4j Python driver is already installed.'
  exit 0
fi

if ! python3 -m pip --version >/dev/null 2>&1; then
  echo 'python3-pip is required; install it in the Gondolin image before retrying.' >&2
  exit 1
fi

python3 -m pip install --user --disable-pip-version-check -r /workspace/requirements.txt
