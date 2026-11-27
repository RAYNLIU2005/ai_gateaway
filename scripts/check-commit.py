#!/usr/bin/env python3
"""Check a commit message file or a CI revision range."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PATTERN = re.compile(
    r"(?:feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"\([a-z0-9][a-z0-9._/-]*\)!?: \S.{0,99}"
)


def valid(subject: str) -> bool:
    return len(subject) <= 120 and bool(PATTERN.fullmatch(subject))


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--range":
        completed = subprocess.run(
            ["git", "log", "--no-merges", "--format=%s", sys.argv[2], "--"],
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        subjects = completed.stdout.splitlines()
    elif len(sys.argv) == 2:
        subjects = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()[:1] or [""]
    else:
        print("Usage: check-commit.py <message-file> | --range <revision-range>", file=sys.stderr)
        return 2
    if any(not valid(subject) for subject in subjects):
        print("Commit subject must use type(scope): subject (max 120 characters).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
