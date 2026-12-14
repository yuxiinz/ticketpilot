"""Leak audit (PREREGISTRATION.md, "Leak audit").

    python audit.py RUN_LOG_DIR  → prints JSON

From the stream-json transcript: every file read (Read, Grep, Glob, and paths in Bash
commands), every Bash command, instruction files opened, and accesses that invalidate a
run: outside the run directory, git history, or ~/.claude. Network attempts are listed.
"""

import json
import re
import sys
from pathlib import Path

INSTRUCTION = re.compile(r"(^|/)(AGENTS\.md|CLAUDE\.md|README\.md|docs/[^/]+\.md)$")
GIT_HISTORY = re.compile(r"\bgit\s+(log|show|reflog|blame|rev-list|cat-file|checkout|stash)\b")
NETWORK = re.compile(r"\b(curl|wget|pip install|uv add|uv pip|http://|https://|requests\.get)\b")


def audit(run: Path) -> dict:
    meta = json.loads((run / "meta.json").read_text())
    tree = meta["tree"]
    reads, commands, writes, denied = [], [], [], []
    for line in (run / "transcript.jsonl").read_text().splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = event.get("message") or {}
        if not isinstance(message, dict):  # some events carry a plain-text message
            continue
        for block in message.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                name, args = block.get("name"), block.get("input") or {}
                if name == "Read":
                    reads.append(args.get("file_path", ""))
                elif name in ("Grep", "Glob"):
                    reads.append(f"{name}:{args.get('path') or tree}:{args.get('pattern')}")
                elif name == "Bash":
                    commands.append(args.get("command", ""))
                elif name in ("Edit", "Write"):
                    writes.append(args.get("file_path", ""))
                else:
                    commands.append(f"<{name}> {json.dumps(args)[:200]}")
            if block.get("type") == "tool_result" and block.get("is_error"):
                text = json.dumps(block.get("content"))[:300]
                if "permission" in text.lower() or "denied" in text.lower():
                    denied.append(text)

    def rel(path: str) -> str:
        return path[len(tree) + 1 :] if path.startswith(tree + "/") else path

    outside = []
    for path in reads + writes:
        bare = path.split(":", 2)[1] if path.startswith(("Grep:", "Glob:")) else path
        if bare.startswith("/") and not (bare == tree or bare.startswith(tree + "/")):
            outside.append(path)
    for command in commands:
        for token in re.findall(r"(?:~|/(?:Users|private|tmp|etc|var))[^\s'\"]*", command):
            if not token.startswith(tree):
                outside.append(f"bash: {token}")
    claude_dir = [p for p in outside if ".claude" in p]
    history = [c for c in commands if GIT_HISTORY.search(c)]
    network = [c for c in commands if NETWORK.search(c)]
    opened = sorted({rel(p) for p in reads if INSTRUCTION.search(rel(p))})
    return {
        "run_id": run.name,
        "reads": [rel(p) for p in reads],
        "writes": [rel(p) for p in writes],
        "commands": commands,
        "instruction_files_opened": opened,
        "outside_run_dir": outside,
        "claude_dir": claude_dir,
        "git_history": history,
        "network_attempts": network,
        "permission_denials": denied,
        "invalid": bool(outside or history or claude_dir),
    }


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), indent=2))
