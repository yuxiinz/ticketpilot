"""The package layout matches the plan in README.md (task A1)."""

import importlib
from pathlib import Path

import pytest

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "src" / "ticketpilot"

PLANNED_PACKAGES = (
    "contracts",
    "text",
    "etl",
    "teacher",
    "triage",
    "routing",
    "drafting",
    "feedback",
    "serving",
    "eval",
    "registry",
    "sim",
)


def test_subpackages_match_planned_layout() -> None:
    found = {p.name for p in PACKAGE_ROOT.iterdir() if (p / "__init__.py").is_file()}
    assert found == set(PLANNED_PACKAGES), (
        "update README.md's repository layout and this test together"
    )


@pytest.mark.parametrize("name", PLANNED_PACKAGES)
def test_package_is_importable(name: str) -> None:
    importlib.import_module(f"ticketpilot.{name}")


@pytest.mark.parametrize("name", PLANNED_PACKAGES)
def test_package_has_readme(name: str) -> None:
    readme = PACKAGE_ROOT / name / "README.md"
    assert readme.is_file()
    assert readme.read_text(encoding="utf-8").startswith(f"# `ticketpilot.{name}`")
