#!/bin/sh
# Runs every check of the project. Usage: scripts/check.sh
set -eu
cd "$(dirname "$0")/.."
bin=.venv/bin
"$bin/ruff" format --check .
"$bin/ruff" check .
"$bin/python" scripts/check-doc-links.py
"$bin/python" scripts/check-secrets.py
for script in scripts/*.sh; do sh -n "$script"; done
"$bin/mypy"
"$bin/pytest" -q
