.DEFAULT_GOAL := help

PNPM ?= pnpm
PYTHON ?= python3
VENV ?= .venv
DOCKER ?= docker
API_DIR := services/api
COMPOSE := $(DOCKER) compose
DB_UPGRADE_TARGET ?= head
DB_DOWNGRADE_TARGET ?= -1

.PHONY: help bootstrap install-web install-api dev-web dev-api dev-worker db-upgrade db-downgrade db-current infra-up infra-worker-up infra-check infra-status infra-down api-types-generate contract-check build lint lint-api typecheck typecheck-api test test-api check check-ci check-api structure clean _require-docker

help: ## Show available commands.
	@awk 'BEGIN {FS = ":.*## "; printf "Usage: make <target>\n\nTargets:\n"} /^[a-zA-Z_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

bootstrap: install-web install-api ## Install frontend and backend development dependencies.

install-web: ## Install JavaScript workspace dependencies.
	$(PNPM) install --frozen-lockfile

install-api: ## Create the Python virtual environment and install the API package.
	test -d $(VENV) || $(PYTHON) -m venv $(VENV)
	@$(VENV)/bin/python -m pip --version >/dev/null 2>&1 || { \
		printf '%s\n' 'The virtual environment is missing pip. Install the OS Python venv package, recreate .venv, and retry.' >&2; \
		exit 1; \
	}
	$(VENV)/bin/python -m pip install --upgrade pip
	$(VENV)/bin/python -m pip install -e "$(API_DIR)[dev]"

dev-web: ## Start the Next.js development server.
	$(PNPM) --filter @ai-travel/web dev

dev-api: ## Start the FastAPI development server.
	$(VENV)/bin/python -m uvicorn travel_planner.main:app --app-dir $(API_DIR)/src --reload

dev-worker: ## Start the asynchronous planning worker (run db-upgrade first).
	TRAVEL_PLANNER_WORKER_FACTORY=travel_planner.agents.worker_runtime:create_runtime \
		$(VENV)/bin/python -m travel_planner.jobs.worker

db-upgrade: ## Upgrade the configured database (DB_UPGRADE_TARGET defaults to head).
	$(VENV)/bin/alembic -c $(API_DIR)/alembic.ini upgrade $(DB_UPGRADE_TARGET)

db-downgrade: ## Downgrade the configured database (DB_DOWNGRADE_TARGET defaults to -1).
	$(VENV)/bin/alembic -c $(API_DIR)/alembic.ini downgrade $(DB_DOWNGRADE_TARGET)

db-current: ## Show the configured database migration revision.
	$(VENV)/bin/alembic -c $(API_DIR)/alembic.ini current

_require-docker:
	@command -v $(DOCKER) >/dev/null 2>&1 || { \
		printf '%s\n' 'Docker is required. Install Docker Engine or Docker Desktop with Compose v2.' >&2; \
		exit 1; \
	}
	@$(COMPOSE) version >/dev/null 2>&1 || { \
		printf '%s\n' 'Docker Compose v2 is required.' >&2; \
		exit 1; \
	}

infra-up: _require-docker ## Build and start PostGIS, Redis, and the API, then verify readiness.
	$(COMPOSE) up --detach --build --wait --wait-timeout 120
	@$(MAKE) --no-print-directory infra-check

infra-worker-up: _require-docker ## Start the optional planning worker after an explicit migration.
	$(COMPOSE) --profile planning up --detach --build worker

infra-check: _require-docker ## Verify the running API reports both infrastructure dependencies ready.
	@api_address="$$( $(COMPOSE) port api 8000 )"; \
		case "$${api_address}" in \
			127.0.0.1:*) ;; \
			*) printf 'unexpected API binding: %s\n' "$${api_address}" >&2; exit 1 ;; \
		esac; \
		$(PYTHON) scripts/check-local-readiness.py --url "http://$${api_address}/health/ready"

infra-status: _require-docker ## Show local container and health status.
	$(COMPOSE) ps

infra-down: _require-docker ## Stop local containers without deleting database or Redis data.
	$(COMPOSE) down --remove-orphans

api-types-generate: ## Export OpenAPI and regenerate the TypeScript API client.
	$(VENV)/bin/python scripts/export-openapi.py
	$(PNPM) --filter @ai-travel/api-client generate

contract-check: ## Fail when OpenAPI or generated TypeScript types have drifted.
	$(VENV)/bin/python scripts/export-openapi.py --check
	$(PNPM) --filter @ai-travel/api-client check:generated

build: ## Build every package that exposes a build script.
	$(PNPM) --recursive --if-present build

lint: lint-api ## Run frontend and backend linters.
	$(PNPM) --recursive --if-present lint

lint-api: ## Run backend lint and formatting checks.
	$(VENV)/bin/ruff check $(API_DIR)
	$(VENV)/bin/ruff format --check $(API_DIR)

typecheck: typecheck-api ## Run frontend and backend static type checks.
	$(PNPM) --recursive --if-present typecheck

typecheck-api: ## Run backend strict static type checks.
	$(VENV)/bin/mypy --config-file $(API_DIR)/pyproject.toml $(API_DIR)/src $(API_DIR)/tests

test: test-api ## Run frontend, shared-package, and backend tests.
	$(PNPM) --recursive --if-present test

test-api: ## Run backend tests using the service pytest configuration.
	$(VENV)/bin/pytest -c $(API_DIR)/pyproject.toml $(API_DIR)/tests

structure: ## Verify the monorepo skeleton and configuration boundaries.
	bash scripts/check-structure.sh

check: structure lint typecheck test contract-check build ## Run all local quality gates.

check-ci: structure lint typecheck test contract-check ## Run the local equivalent of the required CI quality gates.

check-api: lint-api typecheck-api test-api ## Run all backend quality gates.

clean: ## Remove only generated local build and test output.
	$(PNPM) --recursive --if-present clean
	$(VENV)/bin/python -m coverage erase 2>/dev/null || true
