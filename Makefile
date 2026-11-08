UV ?= uv

.PHONY: install test lint format up setup-chatwoot

## Create .venv with Python 3.11 and the exact locked dependencies.
install:
	$(UV) sync --locked

test:
	$(UV) run pytest

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .

## Apply ruff's safe fixes and formatting.
format:
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

## Chatwoot v4.19.0-ce + tp-api + tp-db and the InstallationConfig setup arrive in task A5.
up setup-chatwoot:
	@echo "make $@: not available yet; infra/ is added in task A5 (docs/implementation-plan.md)" >&2
	@exit 1
