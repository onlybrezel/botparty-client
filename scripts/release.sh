#!/bin/sh
# Builds the three files of a release in dist/. Usage: scripts/release.sh
set -eu
cd "$(dirname "$0")/.."
python=python3
if [ -x .venv/bin/python ]; then python=.venv/bin/python; fi
rm -rf dist build
"$python" -m build -q --wheel
cp requirements.txt dist/
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' botparty_robot/__init__.py) \
  SUMS=$(cd dist && sha256sum -- *) \
  "$python" - <<'PYTHON'
import os
from pathlib import Path

script = Path("scripts/install.sh").read_text(encoding="utf-8")
for name in ("VERSION", "SUMS"):
    script = script.replace(f"@{name}@", os.environ[name])
Path("dist/install.sh").write_text(script, encoding="utf-8")
PYTHON
rm -rf build
ls -l dist
