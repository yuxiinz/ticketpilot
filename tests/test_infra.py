"""A5 infrastructure: static checks of Compose, the env template, the setup script and the image.

The stack itself is verified locally with `make up && make setup-chatwoot`; CI has no Docker.
"""

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
INFRA = REPO_ROOT / "infra"
CHATWOOT_IMAGE = "chatwoot/chatwoot:v4.19.0-ce"
INSTALLATION_KEYS = (
    "CAPTAIN_OPENROUTER_DECISION_MODEL_ENDPOINT",
    "CAPTAIN_OPENROUTER_API_KEY",
    "CAPTAIN_OPEN_AI_ENDPOINT",
    "CAPTAIN_OPEN_AI_API_KEY",
)


def compose() -> dict:
    return yaml.safe_load((INFRA / "docker-compose.yaml").read_text())


def env_template() -> dict[str, str]:
    pairs = {}
    for line in (INFRA / ".env.example").read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            pairs[key.strip()] = value.strip()
    return pairs


def test_compose_declares_exactly_the_phase_0_services() -> None:
    assert set(compose()["services"]) == {
        "rails",
        "sidekiq",
        "postgres",
        "redis",
        "tp-api",
        "tp-db",
    }


def test_chatwoot_is_pinned_to_v4_19_0_ce() -> None:
    services = compose()["services"]
    for name in ("rails", "sidekiq"):
        assert services[name]["image"] == CHATWOOT_IMAGE
    text = (INFRA / "docker-compose.yaml").read_text()
    assert set(re.findall(r"chatwoot/chatwoot:\S+", text)) == {CHATWOOT_IMAGE}


def test_published_ports_bind_to_loopback_only() -> None:
    published = {name: service.get("ports", []) for name, service in compose()["services"].items()}
    assert published["rails"] == ["127.0.0.1:${CHATWOOT_HOST_PORT:-3000}:3000"]
    assert published["tp-api"] == ["127.0.0.1:${TP_API_HOST_PORT:-8000}:8000"]
    for name in ("sidekiq", "postgres", "redis", "tp-db"):
        assert published[name] == [], f"{name} must not publish ports"


def test_tp_api_image_is_built_from_the_repository() -> None:
    build = compose()["services"]["tp-api"]["build"]
    assert build["context"] == ".."
    assert (INFRA / Path(build["dockerfile"]).name).is_file()
    assert build["dockerfile"] == "infra/tp-api.Dockerfile"


def test_docker_build_context_is_an_allowlist_without_data() -> None:
    lines = [
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert lines[0] == "*", "start from an empty context, then allow what the image needs"
    allowed = {line.removeprefix("!").rstrip("/") for line in lines[1:]}
    assert allowed == {
        "pyproject.toml",
        "uv.lock",
        ".python-version",
        "README.md",
        "src",
        "configs",
    }


def test_env_template_has_every_setting_and_no_real_secrets() -> None:
    env = env_template()
    required = {
        "SECRET_KEY_BASE",
        "FRONTEND_URL",
        "POSTGRES_PASSWORD",
        "REDIS_PASSWORD",
        "REDIS_URL",
        "SAFE_FETCH_ALLOW_PRIVATE_NETWORK",
        "ENABLE_ACCOUNT_SIGNUP",
        "TP_API_TOKEN",
        "TP_API_URL",
        "TP_WEBHOOK_URL",
        "TP_WEBHOOK_SECRET",
        "TP_DB_PASSWORD",
        "CHATWOOT_ACCOUNT_NAME",
        "CHATWOOT_ADMIN_EMAIL",
        "CHATWOOT_ADMIN_PASSWORD",
    }
    assert required <= set(env)
    secrets = {"SECRET_KEY_BASE", "POSTGRES_PASSWORD", "REDIS_PASSWORD", "TP_API_TOKEN"}
    secrets |= {"TP_WEBHOOK_SECRET", "TP_DB_PASSWORD"}
    for key in secrets:
        assert env[key] == "__GENERATE__", f"{key} must be generated, not committed"
    assert env["CHATWOOT_ADMIN_PASSWORD"] == "__GENERATE_PASSWORD__"
    assert env["SAFE_FETCH_ALLOW_PRIVATE_NETWORK"] == "true"  # webhooks to tp-api (Spike 1)
    assert env["ENABLE_ACCOUNT_SIGNUP"] == "false"
    assert env["TP_API_URL"] == "http://tp-api:8000"  # Chatwoot appends /v1/systemone
    assert env["CHATWOOT_ADMIN_EMAIL"].endswith(".test")
    assert (env["CHATWOOT_HOST_PORT"], env["TP_API_HOST_PORT"]) == ("3000", "8000")
    assert env["FRONTEND_URL"] == "http://localhost:${CHATWOOT_HOST_PORT}"


def test_setup_script_writes_the_four_installation_configs_and_clears_the_cache() -> None:
    script = (INFRA / "setup_chatwoot.rb").read_text()
    for key in INSTALLATION_KEYS:
        assert f"'{key}'" in script
    assert "InstallationConfig" in script
    assert "GlobalConfig.clear_cache" in script
    assert "enable_features!('captain_classifier')" in script
    assert "CHATWOOT_INSTALLATION_ONBOARDING" in script


def test_setup_script_takes_secrets_and_labels_from_outside() -> None:
    script = (INFRA / "setup_chatwoot.rb").read_text()
    for name in ("TP_API_TOKEN", "TP_WEBHOOK_SECRET", "TP_WEBHOOK_URL", "CHATWOOT_ADMIN_PASSWORD"):
        assert f"env!('{name}')" in script
    assert "label_mapping.yaml" in script  # one label source for Chatwoot and tp-api
    assert "webhooks" in script
    mounts = compose()["services"]["rails"]["volumes"]
    assert any(m.startswith("../configs/label_mapping.yaml:") and m.endswith(":ro") for m in mounts)
    assert any(m.startswith("./setup_chatwoot.rb:") and m.endswith(":ro") for m in mounts)


def test_make_targets_run_the_stack() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text()
    assert "not available yet" not in makefile
    for target in ("up:", "setup-chatwoot:", "down:"):
        assert re.search(rf"^{re.escape(target)}", makefile, re.MULTILINE)
    assert "db:chatwoot_prepare" in makefile
    assert "setup_chatwoot.rb" in makefile


def test_the_image_command_is_a_declared_dependency() -> None:
    import tomllib

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]
    names = {re.split(r"[<>=!~\[ ]", dep, maxsplit=1)[0] for dep in project["dependencies"]}
    dockerfile = (INFRA / "tp-api.Dockerfile").read_text()
    assert '"/app/.venv/bin/uvicorn"' in dockerfile
    assert "uvicorn" in names  # the image installs runtime dependencies only (--no-dev)
