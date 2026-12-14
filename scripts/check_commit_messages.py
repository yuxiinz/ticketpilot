"""Check commit subjects against Conventional Commits.

Usage:
    python -m scripts.check_commit_messages <base>..<head>     # CI: every non-merge commit
    python -m scripts.check_commit_messages --message-file F   # commit-msg hook (make hooks)
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

TYPES = (
    "feat",
    "fix",
    "docs",
    "build",
    "ci",
    "test",
    "refactor",
    "perf",
    "style",
    "chore",
    "revert",
)
SUBJECT = re.compile(rf"^(?:{'|'.join(TYPES)})(?:\([a-z0-9][a-z0-9-]*\))?!?: \S.*$")


def subject_problem(subject: str) -> str | None:
    """Return why a subject is invalid, or None if it is valid."""
    if SUBJECT.match(subject):
        return None
    return (
        f"{subject!r} is not a Conventional Commit: use '<type>(<scope>): <summary>' "
        f"with type in {', '.join(TYPES)}"
    )


def subjects_in_range(revision_range: str) -> list[str]:
    base, _, head = revision_range.partition("..")
    first_push = not head or base.strip("0") == ""  # a new branch: check its tip only
    revision_args = ["-1", head or base] if first_push else [revision_range]
    output = subprocess.run(
        ["git", "log", "--no-merges", "--format=%s", *revision_args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in output.splitlines() if line]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("range", nargs="?", help="<base>..<head>")
    group.add_argument("--message-file", type=Path)
    args = parser.parse_args(argv)
    if args.message_file:
        lines = args.message_file.read_text(encoding="utf-8").splitlines()
        subjects = [next((line for line in lines if line and not line.startswith("#")), "")]
    else:
        subjects = subjects_in_range(args.range)
    problems = [problem for subject in subjects if (problem := subject_problem(subject))]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
