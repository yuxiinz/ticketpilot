"""Architecture rules enforced by static checks of `src/` and `scripts/`.

Each rule was prose in AGENTS.md; the failure message says what to do instead.
"""

import ast
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = REPO_ROOT / "src" / "ticketpilot"
ACCESS_GUARD = PACKAGE / "eval" / "access.py"
LLM_SDKS = (
    "anthropic",
    "openai",
    "litellm",
    "google.genai",
    "google.generativeai",
    "mistralai",
    "cohere",
    "groq",
    "together",
)
# The teacher job and the reference-labeling job (docs/data.md §3, §4) live here.
LLM_CALLERS = (PACKAGE / "teacher",)


def _python_files(*roots: Path) -> list[Path]:
    return sorted(path for root in roots if root.exists() for path in root.rglob("*.py"))


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _imported_modules(tree: ast.Module) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


def _base_names(node: ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for base in node.bases:
        target = base.value if isinstance(base, ast.Subscript) else base
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            names.add(target.attr)
    return names


def pydantic_models(tree: ast.Module) -> list[str]:
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and _base_names(node) & {"BaseModel", "RootModel"}
    ]


def llm_imports(tree: ast.Module) -> list[str]:
    imported = _imported_modules(tree)
    return sorted(m for m in imported for sdk in LLM_SDKS if m == sdk or m.startswith(f"{sdk}."))


def preprocessing_functions(tree: ast.Module) -> list[str]:
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name.lstrip("_").startswith(("normalize", "mask", "render_turns", "input_view"))
    ]


SOURCE_FILES = _python_files(PACKAGE, REPO_ROOT / "scripts")


def test_there_is_source_to_check() -> None:
    assert ACCESS_GUARD in SOURCE_FILES


@pytest.mark.parametrize("path", SOURCE_FILES, ids=_rel)
def test_pydantic_models_live_in_contracts(path: Path) -> None:
    if PACKAGE / "contracts" in path.parents:
        return
    models = pydantic_models(_parse(path))
    assert not models, (
        f"{_rel(path)} defines pydantic models {models}. Every boundary model belongs in "
        "src/ticketpilot/contracts/, with docs/interfaces.md and contract tests updated together."
    )


@pytest.mark.parametrize("path", SOURCE_FILES, ids=_rel)
def test_only_the_labeling_jobs_import_llm_sdks(path: Path) -> None:
    if any(root in path.parents for root in LLM_CALLERS):
        return
    found = llm_imports(_parse(path))
    assert not found, (
        f"{_rel(path)} imports LLM SDKs {found}. Only the teacher and reference-labeling jobs "
        "(src/ticketpilot/teacher/) call hosted LLMs, and only on public data."
    )


def _protected_path_forms() -> list[str]:
    config = yaml.safe_load((REPO_ROOT / "configs/data_access.yaml").read_text())
    roots = [dataset["root"] for dataset in config["protected_datasets"]]
    roots += config["raw_sources"] + [config["sealed_index_root"]]
    roots += [config["access_ledger"], config["freeze_registry"]]
    forms = set(roots) | {root.removeprefix("data/") for root in roots}
    return sorted(forms)


PROTECTED_FORMS = _protected_path_forms()


def protected_hits(tree: ast.Module) -> list[str]:
    return sorted(
        {
            form
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            for form in PROTECTED_FORMS
            if form in node.value
        }
    )


@pytest.mark.parametrize("path", SOURCE_FILES, ids=_rel)
def test_protected_paths_are_named_only_by_the_access_guard(path: Path) -> None:
    if path == ACCESS_GUARD:
        return
    hits = protected_hits(_parse(path))
    assert not hits, (
        f"{_rel(path)} names protected data {hits}. Frozen test data, raw sources and audit "
        "records are reached only through ticketpilot.eval.access.AccessGuard (build, audit, or "
        "report with a permitted --milestone); see docs/data.md §5."
    )


@pytest.mark.parametrize("path", SOURCE_FILES, ids=_rel)
def test_text_preprocessing_is_defined_only_in_text(path: Path) -> None:
    if PACKAGE / "text" in path.parents:
        return
    defined = preprocessing_functions(_parse(path))
    assert not defined, (
        f"{_rel(path)} defines preprocessing functions {defined}. Training and serving share "
        "one implementation: import it from ticketpilot.text."
    )


# --- The checks themselves catch violations ---------------------------------------------------


def test_checks_detect_violations() -> None:
    tree = ast.parse(
        "import pydantic\n"
        "from openai import OpenAI\n"
        "import anthropic.types\n"
        "class Row(pydantic.BaseModel): ...\n"
        "class Rows(RootModel[list[int]]): ...\n"
        "def normalize_text(s): ...\n"
        "LABELS = 'data/labeled/twitter_test/v1/labels.jsonl'\n"
        "RAW = Path('raw/twitter') / 'twcs.csv'\n"
    )
    assert pydantic_models(tree) == ["Row", "Rows"]
    assert llm_imports(tree) == ["anthropic.types", "openai"]
    assert preprocessing_functions(tree) == ["normalize_text"]
    assert protected_hits(tree) == [
        "data/labeled/twitter_test",
        "labeled/twitter_test",
        "raw/twitter",
    ]


def test_checks_allow_ordinary_code() -> None:
    tree = ast.parse(
        "from pydantic import ValidationError\n"
        "from ticketpilot.text import normalize_transcript\n"
        "IDENTITY = 'twitter_test@1'\n"
        "TRAIN = 'data/curated/twitter/v1/train.parquet'\n"
        "def score(t): return normalize_transcript(t)\n"
    )
    assert pydantic_models(tree) == []
    assert llm_imports(tree) == []
    assert preprocessing_functions(tree) == []
    assert protected_hits(tree) == []
