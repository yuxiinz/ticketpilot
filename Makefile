UV ?= uv

.PHONY: install test lint format hooks up setup-chatwoot down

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

COMPOSE = docker compose -f infra/docker-compose.yaml --env-file infra/.env

## Generate infra/.env (secrets, demo login) from infra/.env.example; reruns keep existing values.
infra/.env: infra/.env.example
	$(UV) run python -m scripts.make_env infra/.env.example infra/.env

## Start Chatwoot v4.19.0-ce, tp-api and tp-db (Chatwoot on http://localhost:3000).
up: infra/.env
	$(COMPOSE) up -d --wait postgres redis tp-db
	$(COMPOSE) run --rm rails bundle exec rails db:chatwoot_prepare
	$(COMPOSE) up -d --build

## Point Chatwoot at tp-api, enable the classifier, create the webhook, labels and a demo login.
setup-chatwoot: infra/.env
	$(COMPOSE) exec -T rails bundle exec rails runner /ticketpilot/setup_chatwoot.rb

## Stop the stack (volumes are kept; `docker compose ... down -v` removes them).
down:
	$(COMPOSE) down
