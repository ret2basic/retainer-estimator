#!/usr/bin/env python3
"""Estimate nSLOC for a PR commit range.

This script counts the number of non-comment, non-import lines added to
source files (excluding tests and Markdown) between a base commit and head
commit. The estimate is converted into reviewer days using a rate of
250 nSLOC/day. An optional LLM prompt mode helps assess change complexity.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Iterable, Optional


IMPORT_PATTERNS = (
    re.compile(r"^(import\b|from\b)", re.IGNORECASE),
    re.compile(r"^#\s*include\b", re.IGNORECASE),
    re.compile(r"^use\s+[A-Za-z0-9_:]+;$"),
)

COMMENT_PREFIXES = ("//", "#", "/*", "*", "--")

TEST_FILE_SUFFIXES = (
    "_test.go",
    "_test.py",
    "_test.ts",
    "_test.js",
    ".spec.ts",
    ".spec.js",
    ".test.ts",
    ".test.js",
    ".test.tsx",
    ".test.jsx",
    ".spec.tsx",
    ".spec.jsx",
)


@dataclass(frozen=True)
class LineStat:
    path: str
    content: str


def run_git_diff(base_ref: str, head_ref: str, repo_path: str) -> str:
    """Return the unified diff between base and head."""
    try:
        result = subprocess.run(
            ["git", "diff", f"{base_ref}...{head_ref}", "--unified=0", "--no-color"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=repo_path,
        )
        return result.stdout
    except subprocess.CalledProcessError as exc:  # pragma: no cover
        print("Failed to compute git diff:", exc.stderr.strip(), file=sys.stderr)
        raise SystemExit(exc.returncode)


def is_test_file(path: str) -> bool:
    lower_path = path.lower()
    parts = lower_path.split(os.sep)
    if any(part in {"test", "tests", "__tests__", "__snapshots__"} for part in parts):
        return True
    filename = os.path.basename(lower_path)
    if filename.startswith("test_") or filename.endswith("_test"):
        return True
    if any(filename.endswith(suffix) for suffix in TEST_FILE_SUFFIXES):
        return True
    if ".story." in filename or ".stories." in filename:
        return True
    return False


def is_countable_line(line: LineStat) -> bool:
    stripped = line.content.strip()
    if not stripped:
        return False
    if any(stripped.startswith(prefix) for prefix in COMMENT_PREFIXES):
        return False
    if any(pattern.match(stripped) for pattern in IMPORT_PATTERNS):
        return False
    if line.path.lower().endswith(".md"):
        return False
    return True


def iter_added_lines(diff_text: str) -> Iterable[LineStat]:
    current_path: Optional[str] = None
    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ b/"):
            current_path = raw_line[6:]
            continue
        if raw_line.startswith("+++ "):
            current_path = raw_line[4:].strip()
            continue
        if raw_line.startswith("@@"):
            continue
        if not raw_line.startswith("+") or raw_line.startswith("+++"):
            continue
        if current_path is None:
            continue
        yield LineStat(path=current_path, content=raw_line[1:])


def collect_nsloc(base_ref: str, head_ref: str, repo_path: str) -> tuple[int, list[LineStat]]:
    diff_text = run_git_diff(base_ref, head_ref, repo_path)
    added_lines = list(iter_added_lines(diff_text))
    filtered = [
        line
        for line in added_lines
        if not is_test_file(line.path) and is_countable_line(line)
    ]
    return len(filtered), filtered


def format_llm_prompt(base_ref: str, head_ref: str, nsloc: int, sample_lines: list[LineStat]) -> str:
    bullet_lines = []
    files_touched = sorted({line.path for line in sample_lines})
    for path in files_touched[:10]:
        bullet_lines.append(f"- {path}")
    sample_snippets = "\n".join(
        f"File: {line.path}\n  {line.content.strip()}" for line in sample_lines[:20]
    )
    prompt = f"""
You are assisting with code review capacity planning.

Base ref: {base_ref}
Head ref: {head_ref}
Estimated nSLOC (excluding tests/imports/comments/docs): {nsloc}

Changed files:
{os.linesep.join(bullet_lines) if bullet_lines else '  (no countable files)'}

Sample additions:
{sample_snippets if sample_snippets else '  (no sample lines available)'}

Classify the overall code complexity as one of: simple, normal, difficult.
Return only the single word label.
""".strip()
    return prompt


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Estimate nSLOC for a PR range.")
    parser.add_argument("--base", default="origin/main", help="Base ref to diff against.")
    parser.add_argument("--head", default="HEAD", help="Head ref to evaluate.")
    parser.add_argument(
        "--repo",
        default=".",
        help="Path to the git repository to analyze.",
    )
    parser.add_argument(
        "--complexity",
        choices=["simple", "normal", "difficult", "llm"],
        default="normal",
        help="Complexity level to report. Use 'llm' to generate an LLM prompt.",
    )
    parser.add_argument(
        "--llm-response",
        choices=["simple", "normal", "difficult"],
        help="If provided with --complexity llm, overrides the LLM classification.",
    )
    args = parser.parse_args(argv)

    repo_path = os.path.abspath(args.repo)
    if not os.path.isdir(repo_path):
        print(f"Provided repo path is not a directory: {repo_path}", file=sys.stderr)
        return 2

    try:
        rev_parse = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=repo_path,
        )
    except subprocess.CalledProcessError as exc:
        print(f"Failed to access git repository at {repo_path}: {exc.stderr.strip()}", file=sys.stderr)
        return exc.returncode

    if rev_parse.stdout.strip() != "true":
        print(f"Path is not inside a git repository: {repo_path}", file=sys.stderr)
        return 2

    nsloc_count, counted_lines = collect_nsloc(args.base, args.head, repo_path)
    estimated_days = nsloc_count / 250 if nsloc_count else 0.0
    estimated_days_ceiling = math.ceil(estimated_days)

    final_complexity = args.complexity
    if args.complexity == "llm":
        if args.llm_response:
            final_complexity = args.llm_response
        else:
            prompt = format_llm_prompt(args.base, args.head, nsloc_count, counted_lines)
            print("LLM_PROMPT_START")
            print(prompt)
            print("LLM_PROMPT_END")
            print("Re-run with --llm-response once you have the classification.")
            return 0

    print(f"Repository path   : {repo_path}")
    print(f"Base ref          : {args.base}")
    print(f"Head ref          : {args.head}")
    print(f"Counted nSLOC     : {nsloc_count}")
    print(f"Complexity        : {final_complexity}")
    print(f"Estimated days    : {estimated_days:.2f} (~{estimated_days_ceiling} day(s) @250 nSLOC/day)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
