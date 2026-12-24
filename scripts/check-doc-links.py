#!/usr/bin/env python3
"""Finds broken links between the Markdown files."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.parse import unquote

LINK = re.compile(r"\[[^]]+\]\(([^)]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")


def github_slug(value: str) -> str:
    value = re.sub(r"<[^>]+>", "", value).strip().lower()
    value = re.sub(r"[^\w\- ]", "", value, flags=re.UNICODE)
    return re.sub(r"\s", "-", value)


def anchors(document: Path) -> set[str]:
    found: set[str] = set()
    counts: dict[str, int] = {}
    for line in document.read_text(encoding="utf-8").splitlines():
        match = HEADING.match(line)
        if not match:
            continue
        base = github_slug(match.group(1))
        duplicate = counts.get(base, 0)
        counts[base] = duplicate + 1
        found.add(base if duplicate == 0 else f"{base}-{duplicate}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("documents", nargs="*", type=Path)
    documents = parser.parse_args(argv).documents or [
        *Path().glob("*.md"),
        *Path("docs").glob("*.md"),
    ]
    failures: list[str] = []
    for document in documents:
        for line_number, line in enumerate(document.read_text(encoding="utf-8").splitlines(), 1):
            for link in LINK.findall(line):
                link = link.strip().split(" ", 1)[0]
                if "://" in link or link.startswith("mailto:"):
                    continue
                target, _, anchor = link.partition("#")
                resolved = (document.parent / unquote(target)).resolve() if target else document
                if not resolved.exists():
                    failures.append(f"{document}:{line_number}: missing {target}")
                elif anchor and unquote(anchor).lower() not in anchors(resolved):
                    failures.append(f"{document}:{line_number}: missing anchor #{anchor}")
    if failures:
        print("\n".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
