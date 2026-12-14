"""Conventional Commits subjects, checked in CI and by the optional commit-msg hook."""

from pathlib import Path

import pytest

from scripts.check_commit_messages import main, subject_problem


@pytest.mark.parametrize(
    "subject",
    [
        "feat(eval): B0 access guard for protected test data",
        "docs: design v3.3 (DOC2) — LLM reference panel replaces human annotation",
        "build: Python 3.11 tooling, Makefile and CI (A1)",
        "fix(serving)!: reject empty tokens",
        "refactor(contracts): move ServingSettings",
    ],
)
def test_valid_subjects(subject: str) -> None:
    assert subject_problem(subject) is None


@pytest.mark.parametrize(
    "subject",
    [
        "Add access guard",
        "feat: ",
        "feat:missing space",
        "Feat(eval): capitalized type",
        "feature(eval): unknown type",
        "feat(Eval): uppercase scope",
        "",
    ],
)
def test_invalid_subjects(subject: str) -> None:
    assert subject_problem(subject) is not None


def test_message_file_mode_checks_the_first_non_comment_line(tmp_path: Path) -> None:
    good = tmp_path / "good"
    good.write_text("# comment\ntest: add probes\n\nbody\n")
    bad = tmp_path / "bad"
    bad.write_text("added probes\n")
    assert main(["--message-file", str(good)]) == 0
    assert main(["--message-file", str(bad)]) == 1
