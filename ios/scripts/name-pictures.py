"""Gives the exported attachments of a test run the names from the tests."""

import json
import re
import sys
from pathlib import Path

folder = Path(sys.argv[1])
manifest = folder / "manifest.json"
for test in json.loads(manifest.read_text()):
    name = re.sub(r"^test|\(\)$", "", test["testIdentifier"].split("/")[-1])
    for item in test["attachments"]:
        file = folder / item["exportedFileName"]
        label = item["suggestedHumanReadableName"].split("_")[0]
        if file.exists():
            file.rename(folder / f"{name}-{label}{file.suffix}")
manifest.unlink()
