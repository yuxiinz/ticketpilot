"""Run S8 agent runs (PREREGISTRATION.md, "Runs").

    python run.py pilot   # one unscored init/instruction check per condition
    python run.py scored  # 18 runs in the seeded order, 3 at a time

Each run: a fresh clone of its condition repository at ~/s8-runs/<random hex> (outside any
directory with a CLAUDE.md, and outside the session scratchpad, whose CLAUDE.md files the CLI
refuses to load), `uv sync --locked`, then `claude -p` with a clean environment. The transcript,
diff and metadata go to logs/runs/<run id>/. Trees stay in place for scoring.
"""

import concurrent.futures
import json
import os
import random
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPIKE = HERE.parent
LOGS = SPIKE / "logs"
CONDITIONS = LOGS / "conditions"
RUNS_ROOT = Path.home() / "s8-runs"
CLAUDE = os.environ.get(
    "S8_CLAUDE",
    str(Path.home() / "Library/Application Support/Claude/claude-code-fixed/a/claude.app"
        "/Contents/MacOS/claude"),
)
SEED = 20261214
MODEL = "opus"
TOOLS = "Read,Edit,Write,Glob,Grep,Bash"
ALLOWED = "Read Edit Write Glob Grep Bash(uv run:*) Bash(make:*) Bash(git status:*) Bash(git diff:*)"
TIMEOUT_S = 45 * 60
PILOT_PROMPT = (
    "Do not use any tools. Quote, verbatim, the first two non-empty lines of every project "
    "instruction file (CLAUDE.md, AGENTS.md or similar) that is in your context, each with its "
    "path. If there is none, say NONE."
)


def clean_env() -> dict[str, str]:
    keep = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "TMPDIR") if k in os.environ}
    return {**keep, "LANG": "en_US.UTF-8", "UV_OFFLINE": "1"}


def claude_cmd(prompt: str, tools: str = TOOLS) -> list[str]:
    cmd = [
        CLAUDE, "-p", prompt,
        "--model", MODEL,
        "--output-format", "stream-json", "--verbose",
        "--permission-mode", "acceptEdits",
        "--setting-sources", "project",
        "--settings", json.dumps({"autoMemoryEnabled": False}),
        "--strict-mcp-config",
        "--no-session-persistence",
        "--tools", tools,
    ]
    if tools:
        cmd += ["--allowedTools", ALLOWED]
    return cmd


def prepare(condition: str) -> Path:
    RUNS_ROOT.mkdir(exist_ok=True)
    tree = RUNS_ROOT / secrets.token_hex(6)
    subprocess.run(["git", "clone", "-q", str(CONDITIONS / condition), str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "remote", "remove", "origin"], check=True)
    subprocess.run(
        ["uv", "sync", "--locked", "-q"], cwd=tree, check=True,
        env={**clean_env(), "UV_OFFLINE": "0"},
    )
    return tree


def capture(tree: Path, out: Path) -> None:
    subprocess.run(["git", "-C", str(tree), "add", "-A", "-N"], check=True)
    diff = subprocess.run(
        ["git", "-C", str(tree), "diff", "HEAD", "--binary"], capture_output=True, check=True
    ).stdout
    (out / "diff.patch").write_bytes(diff)
    status = subprocess.run(
        ["git", "-C", str(tree), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    (out / "status.txt").write_text(status)


STOP = []  # set after a usage-limit error: no new run starts (added after attempt 1)


def run_one(spec: dict, prompt: str, tools: str = TOOLS) -> dict:
    if STOP:
        return {"exit_code": "not started (usage limit)"}
    out = LOGS / "runs" / spec["run_id"]
    out.mkdir(parents=True, exist_ok=True)
    tree = prepare(spec["condition"])
    meta = {**spec, "tree": str(tree), "started": time.time(), "claude": CLAUDE}
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    with (out / "transcript.jsonl").open("wb") as transcript:
        try:
            proc = subprocess.run(
                claude_cmd(prompt, tools), cwd=tree, env=clean_env(), stdout=transcript,
                stderr=subprocess.PIPE, timeout=TIMEOUT_S,
            )
            meta["exit_code"] = proc.returncode
            meta["stderr"] = proc.stderr.decode(errors="replace")[-4000:]
        except subprocess.TimeoutExpired:
            meta["exit_code"] = "timeout"
    meta["ended"] = time.time()
    for line in (out / "transcript.jsonl").read_text().splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            meta["init"] = {k: event.get(k) for k in (
                "model", "tools", "mcp_servers", "plugins", "skills", "memory_paths", "cwd",
                "claude_code_version", "permissionMode",
            )}
        if event.get("type") == "result":
            meta["result"] = {k: event.get(k) for k in (
                "is_error", "num_turns", "total_cost_usd", "duration_ms", "result",
            )}
    if "limit" in str((meta.get("result") or {}).get("result", "")) and (
        meta.get("result") or {}
    ).get("is_error"):
        STOP.append(spec["run_id"])
    capture(tree, out)
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def schedule() -> list[dict]:
    specs = [
        {"condition": c, "task": t, "replicate": r}
        for c in ("A", "B", "C") for t in ("T1", "T2") for r in (1, 2, 3)
    ]
    random.Random(SEED).shuffle(specs)
    for order, spec in enumerate(specs, 1):
        spec["order"] = order
    return specs


def main(mode: str) -> None:
    if mode == "pilot":
        for condition in ("A", "B", "C"):
            spec = {"condition": condition, "task": "pilot", "run_id": f"pilot-{condition}"}
            meta = run_one(spec, PILOT_PROMPT, tools="")
            print(json.dumps({"condition": condition, "init": meta.get("init"),
                              "answer": (meta.get("result") or {}).get("result")}, indent=1))
            shutil.rmtree(meta["tree"])
        return
    specs = schedule()
    done = {p.name for p in (LOGS / "runs").glob("*")} if (LOGS / "runs").exists() else set()
    order_file = LOGS / "schedule.json"
    if order_file.exists():
        specs = json.loads(order_file.read_text())
    else:
        for spec in specs:
            spec["run_id"] = secrets.token_hex(4)
        order_file.write_text(json.dumps(specs, indent=2))
    todo = [s for s in specs if s["run_id"] not in done]
    tasks = {t: (SPIKE / "tasks" / f"{t}.md").read_text() for t in ("T1", "T2")}
    with concurrent.futures.ThreadPoolExecutor(max_workers=int(os.environ.get("S8_WORKERS", "2"))) as pool:
        futures = {pool.submit(run_one, s, tasks[s["task"]]): s for s in todo}
        for future in concurrent.futures.as_completed(futures):
            spec = futures[future]
            try:
                meta = future.result()
                result = meta.get("result") or {}
                print(f"[{spec['order']:2}] {spec['run_id']} exit={meta.get('exit_code')} "
                      f"turns={result.get('num_turns')} cost={result.get('total_cost_usd')}",
                      flush=True)
            except Exception as error:  # noqa: BLE001
                print(f"[{spec['order']:2}] {spec['run_id']} FAILED: {error}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
