#!/usr/bin/env python3
"""Validate exactly the blobs being committed, not unstaged work."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, cwd: Path = ROOT, data: bytes | None = None) -> None:
    subprocess.run(args, cwd=cwd, input=data, check=True)


def main() -> None:
    run("git", "diff", "--cached", "--check")
    paths = (
        subprocess.check_output(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"], cwd=ROOT
        )
        .decode()
        .split("\0")
    )
    for path in filter(None, paths):
        if path.endswith(".py") and path.startswith(("backend/", "scripts/")):
            directory = ROOT / "backend"
            filename = (
                path.removeprefix("backend/") if path.startswith("backend/") else "../" + path
            )
            ruff = directory / ".venv/bin/ruff"
            if not ruff.is_file():
                raise SystemExit("Run make install before committing Python files.")
            blob = subprocess.check_output(["git", "show", f":{path}"], cwd=ROOT)
            run(
                str(ruff),
                "format",
                "--check",
                "--stdin-filename",
                filename,
                "-",
                cwd=directory,
                data=blob,
            )
            run(str(ruff), "check", "--stdin-filename", filename, "-", cwd=directory, data=blob)
        elif (
            path.startswith("frontend/")
            and path.endswith(
                (".vue", ".ts", ".js", ".mjs", ".css", ".json", ".html", ".yaml", ".yml", ".md")
            )
            and not path.endswith("/package-lock.json")
        ):
            directory = ROOT / "frontend"
            prettier = directory / "node_modules/.bin/prettier"
            if not prettier.is_file():
                raise SystemExit("Run make install before committing frontend files.")
            blob = subprocess.check_output(["git", "show", f":{path}"], cwd=ROOT)
            run(
                str(prettier),
                "--check",
                "--stdin-filepath",
                path.removeprefix("frontend/"),
                cwd=directory,
                data=blob,
            )


if __name__ == "__main__":
    main()
