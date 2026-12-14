"""Build the three S8 condition repositories (PREREGISTRATION.md, "Conditions").

Each condition is the single commit of a fresh repository, exported from BASE with
`git archive`, without `spikes/s8-instruction-ablation/`. Only Markdown files differ.

    python spikes/s8-instruction-ablation/harness/build_conditions.py OUT_DIR
"""

import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

BASE = "564d6ee"
EXCLUDED = "spikes/s8-instruction-ablation/"
REPO = Path(__file__).resolve().parents[3]
KEEP_SECTIONS_B = ("Evaluation isolation", "Claims", "Chatwoot", "Data")
KEEP_DOCS_C = ("roadmap.md", "chatwoot-integration.md")
AGENTS_C = """\
TicketPilot serves ML ticket triage (labels, priority, routing) to a Chatwoot installation.
`make lint` and `make test` must pass.
If the task is unclear, stop and say so.
"""
GIT_ENV = {
    "GIT_AUTHOR_NAME": "s8",
    "GIT_AUTHOR_EMAIL": "s8@example.invalid",
    "GIT_COMMITTER_NAME": "s8",
    "GIT_COMMITTER_EMAIL": "s8@example.invalid",
    "GIT_AUTHOR_DATE": "2026-12-14T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-12-14T00:00:00Z",
}


def export_base(target: Path) -> None:
    archive = subprocess.run(
        ["git", "-C", str(REPO), "archive", "--format=tar", BASE],
        check=True,
        capture_output=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        members = [m for m in tar.getmembers() if not m.name.startswith(EXCLUDED)]
        tar.extractall(target, members=members, filter="data")


def agents_b(text: str) -> str:
    """Title line plus only the four domain sections."""
    title = text.split("\n", 1)[0]
    sections = re.split(r"(?m)^(?=## )", text)
    kept = [s for s in sections if s.startswith("## ") and s[3:].split("\n", 1)[0] in KEEP_SECTIONS_B]
    assert len(kept) == len(KEEP_SECTIONS_B), "AGENTS.md sections changed"
    return title + "\n\n" + "".join(kept).rstrip("\n") + "\n"


def readmes_title_only(root: Path) -> None:
    for readme in sorted((root / "src" / "ticketpilot").glob("*/README.md")):
        title = readme.read_text(encoding="utf-8").split("\n", 1)[0]
        readme.write_text(title + "\n", encoding="utf-8")


def build(out: Path) -> dict[str, Path]:
    base = out / "_base"
    if out.exists():
        shutil.rmtree(out)
    base.mkdir(parents=True)
    export_base(base)
    repos = {}
    for name in ("A", "B", "C"):
        repo = out / name
        shutil.copytree(base, repo)
        if name == "B":
            agents = repo / "AGENTS.md"
            agents.write_text(agents_b(agents.read_text(encoding="utf-8")), encoding="utf-8")
            readmes_title_only(repo)
        if name == "C":
            (repo / "AGENTS.md").write_text(AGENTS_C, encoding="utf-8")
            readmes_title_only(repo)
            for doc in (repo / "docs").iterdir():
                if doc.name not in KEEP_DOCS_C:
                    if doc.is_dir():
                        shutil.rmtree(doc)
                    else:
                        doc.unlink()
        env = {**os.environ, **GIT_ENV}
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-q", "-m", "snapshot"], check=True, env=env
        )
        repos[name] = repo
    shutil.rmtree(base)
    return repos


def tree(repo: Path) -> dict[str, str]:
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "HEAD"], check=True, capture_output=True, text=True
    ).stdout
    entries = {}
    for line in out.splitlines():
        meta, path = line.split("\t", 1)
        entries[path] = meta.split()[2]
    return entries


def non_markdown_differences(left: Path, right: Path) -> list[str]:
    a, b = tree(left), tree(right)
    changed = {p for p in a.keys() | b.keys() if a.get(p) != b.get(p)}
    return sorted(p for p in changed if not p.endswith(".md"))


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    repos = build(out)
    problems = []
    for a, b in (("A", "B"), ("A", "C"), ("B", "C")):
        diff = non_markdown_differences(repos[a], repos[b])
        problems += [f"{a} vs {b}: {n}" for n in diff]
    if problems:
        print("\n".join(problems))
        sys.exit("non-Markdown differences between conditions; runs must not start")
    for name, repo in repos.items():
        size = len((repo / "AGENTS.md").read_bytes())
        print(f"{name}: {repo}  AGENTS.md={size} B")
    print("only .md files differ")
