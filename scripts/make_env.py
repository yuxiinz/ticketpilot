"""Generate `infra/.env` from `infra/.env.example` (task A5).

`__GENERATE__` becomes a random hex secret and `__GENERATE_PASSWORD__` a password that meets
Chatwoot's rules; `${NAME}` expands to another key's value. Values already in the target are
kept, so a rerun only adds new keys and never rotates secrets. The file is written with mode 0600
and is ignored by git.

Usage: uv run python -m scripts.make_env [template] [target]
"""

import os
import re
import secrets
import string
import sys
from pathlib import Path

GENERATE = "__GENERATE__"
GENERATE_PASSWORD = "__GENERATE_PASSWORD__"
# Chatwoot's `password_has_required_content`: upper, lower, digit and a special character.
PASSWORD_RULES = (r"[A-Z]", r"[a-z]", r"[0-9]", r"[!@#$%^&*()_+\-=\[\]{}|\"/\\.,`<>:;?~']")
_REFERENCE = re.compile(r"\$\{([A-Z0-9_]+)\}")


def generate_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        body = "".join(secrets.choice(alphabet) for _ in range(length - 1))
        password = body + secrets.choice("!@#%^*-_")
        if all(re.search(rule, password) for rule in PASSWORD_RULES):
            return password


def _parse(text: str) -> dict[str, str]:
    values = {}
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def _expand(key: str, value: str, resolved: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in resolved:
            raise ValueError(f"{key} refers to ${{{name}}}, which is not defined above it")
        return resolved[name]

    return _REFERENCE.sub(replace, value)


def render(template: str, existing: dict[str, str]) -> str:
    """Fill the template, keeping existing values; comments and order are preserved."""
    resolved: dict[str, str] = {}
    lines = []
    for line in template.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
            lines.append(line)
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if key in existing:
            value = existing[key]
        elif value == GENERATE:
            value = secrets.token_hex(32)
        elif value == GENERATE_PASSWORD:
            value = generate_password()
        else:
            value = _expand(key, value, resolved)
        resolved[key] = value
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def make_env(template: Path, target: Path) -> None:
    existing = _parse(target.read_text()) if target.exists() else {}
    text = render(template.read_text(), existing)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)
    os.chmod(target, 0o600)


def main(argv: list[str]) -> int:
    template = Path(argv[0]) if argv else Path("infra/.env.example")
    target = Path(argv[1]) if len(argv) > 1 else template.with_name(".env")
    make_env(template, target)
    print(f"wrote {target} (mode 0600; values are not printed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
