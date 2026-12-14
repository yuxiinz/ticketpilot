UV ?= uv

.PHONY: install test lint format hooks up setup-chatwoot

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

## Install a commit-msg hook that runs the CI commit-message check locally.
hooks:
	printf '#!/bin/sh\nexec $(UV) run python -m scripts.check_commit_messages --message-file "$$1"\n' > .git/hooks/commit-msg
	chmod +x .git/hooks/commit-msg

## Chatwoot v4.19.0-ce + tp-api + tp-db and the InstallationConfig setup arrive in task A5.
up setup-chatwoot:
	@echo "make $@: not available yet; infra/ is added in task A5 (docs/implementation-plan.md)" >&2
	@exit 1
