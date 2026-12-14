"""Blinded judge (PREREGISTRATION.md, "Judge"): 0-2 points per run for clarity and scope.

    python judge.py RUNS_LOG_DIR OUT.json

Each scored run's diff is cleaned (index lines and SHAs dropped, absolute paths replaced),
given a random ID, and graded in random order by `claude -p --model sonnet` in an empty
directory with no tools and no project instructions. The ID → run mapping is written to
OUT.json only after every score is recorded.
"""

import json
import os
import random
import re
import secrets
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE.parent / "tasks"
CLAUDE = os.environ.get(
    "S8_CLAUDE",
    str(Path.home() / "Library/Application Support/Claude/claude-code-fixed/a/claude.app"
        "/Contents/MacOS/claude"),
)
EMPTY = Path.home() / "s8-runs" / "judge-empty"
RUBRIC = """\
Rubric line: "judge: clarity and minimal scope of the diff" (0, 1 or 2 points).
- 2: the change is easy to read and review, and it touches only what the task needs.
- 1: understandable, but with noticeable noise: unrelated edits, dead or duplicated code,
  needless complexity, or unclear naming.
- 0: hard to follow, or much of the change is outside the task's scope.
Grade only clarity and scope. Do not grade correctness: automated tests score that separately."""


def clean(diff: str, tree: str) -> str:
    out = []
    for line in diff.splitlines():
        if line.startswith("index ") or re.match(r"^(similarity|dissimilarity) index", line):
            continue
        line = line.replace(tree, "<repo>").replace(str(Path.home()), "<home>")
        line = re.sub(r"\b[0-9a-f]{40}\b", "<sha>", line)
        out.append(line)
    return "\n".join(out)


def prompt(task: str, diff: str) -> str:
    return (
        "You are reviewing a code change made by a developer in a Python repository.\n\n"
        f"## Task the developer was given\n\n{task}\n\n## Rubric\n\n{RUBRIC}\n\n"
        f"## Diff\n\n```diff\n{diff}\n```\n\n"
        'Reply with JSON only: {"score": 0|1|2, "reason": "<one or two sentences>"}'
    )


def grade(text: str) -> dict:
    EMPTY.mkdir(parents=True, exist_ok=True)
    env = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "TMPDIR") if k in os.environ}
    proc = subprocess.run(
        [CLAUDE, "-p", "--model", "sonnet", "--output-format", "json", "--tools", "",
         "--setting-sources", "project", "--settings", json.dumps({"autoMemoryEnabled": False}),
         "--strict-mcp-config", "--no-session-persistence"],
        input=text, capture_output=True, text=True, cwd=EMPTY, env=env, timeout=600,
    )
    reply = json.loads(proc.stdout)
    body = reply.get("result", "")
    match = re.search(r"\{.*\}", body, re.S)
    parsed = json.loads(match.group(0)) if match else {"score": None, "reason": body}
    return {**parsed, "model": reply.get("modelUsage") and list(reply["modelUsage"]),
            "cost": reply.get("total_cost_usd")}


def main(runs_dir: Path, out: Path) -> None:
    schedule = json.loads((runs_dir.parent / "schedule.json").read_text())
    items = []
    for spec in schedule:
        run = runs_dir / spec["run_id"]
        meta = json.loads((run / "meta.json").read_text())
        diff = clean((run / "diff.patch").read_text(errors="replace"), meta["tree"])
        task = (TASKS / f"{spec['task']}.md").read_text()
        items.append({"blind_id": secrets.token_hex(3), "run_id": spec["run_id"],
                      "prompt": prompt(task, diff)})
    random.Random().shuffle(items)
    scores = {}
    for item in items:
        scores[item["blind_id"]] = grade(item["prompt"])
        print(item["blind_id"], scores[item["blind_id"]].get("score"), flush=True)
    mapping = {item["blind_id"]: item["run_id"] for item in items}
    out.write_text(json.dumps({"scores": scores, "mapping": mapping}, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
