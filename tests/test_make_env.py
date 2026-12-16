"""scripts/make_env.py: generate infra/.env from the committed template (A5)."""

import re
import stat
from pathlib import Path

import pytest

from scripts.make_env import PASSWORD_RULES, generate_password, make_env, render

TEMPLATE = """# comment stays
SECRET_KEY_BASE=__GENERATE__
REDIS_PASSWORD=__GENERATE__
REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379
ADMIN_PASSWORD=__GENERATE_PASSWORD__
FRONTEND_URL=http://localhost:3000
"""


def parse(text: str) -> dict[str, str]:
    return dict(
        line.split("=", 1) for line in text.splitlines() if line and not line.startswith("#")
    )


def test_render_generates_secrets_and_expands_references() -> None:
    env = parse(render(TEMPLATE, existing={}))
    assert re.fullmatch(r"[0-9a-f]{64,}", env["SECRET_KEY_BASE"])
    assert env["REDIS_PASSWORD"] != env["SECRET_KEY_BASE"]
    assert env["REDIS_URL"] == f"redis://:{env['REDIS_PASSWORD']}@redis:6379"
    assert env["FRONTEND_URL"] == "http://localhost:3000"
    assert "__GENERATE" not in render(TEMPLATE, existing={})


def test_generated_passwords_meet_chatwoots_rules() -> None:
    for _ in range(50):
        password = generate_password()
        assert all(re.search(rule, password) for rule in PASSWORD_RULES)
        assert len(password) >= 16


def test_existing_values_are_kept_and_new_keys_added() -> None:
    first = parse(render(TEMPLATE, existing={}))
    kept = {key: value for key, value in first.items() if key != "ADMIN_PASSWORD"}
    second = parse(render(TEMPLATE, existing=kept))
    for key, value in kept.items():
        assert second[key] == value
    assert second["ADMIN_PASSWORD"]


def test_unknown_reference_fails() -> None:
    with pytest.raises(ValueError, match="MISSING"):
        render("A=${MISSING}\n", existing={})


def test_make_env_writes_a_private_file_and_is_rerunnable(tmp_path: Path) -> None:
    template = tmp_path / ".env.example"
    template.write_text(TEMPLATE)
    target = tmp_path / ".env"
    make_env(template, target)
    first = target.read_text()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    make_env(template, target)
    assert target.read_text() == first  # secrets never rotate on a rerun
