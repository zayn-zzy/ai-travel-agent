.DEFAULT_GOAL := help

PNPM ?= pnpm
PYTHON ?= python3
VENV ?= .venv
API_DIR := services/api

.PHONY: help bootstrap install-web install-api dev-web dev-api build lint typecheck test check structure clean

help: ## Show available commands.
	@awk 'BEGIN {FS = ":.*## "; printf "Usage: make <target>\n\nTargets:\n"} /^[a-zA-Z_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

bootstrap: install-web install-api ## Install frontend and backend development dependencies.

install-web: ## Install JavaScript workspace dependencies.
	$(PNPM) install --frozen-lockfile

install-api: ## Create the Python virtual environment and install the API package.
	test -d $(VENV) || $(PYTHON) -m venv $(VENV)
	$(VENV)/bin/python -m pip install --upgrade pip
	$(VENV)/bin/python -m pip install -e "$(API_DIR)[dev]"

dev-web: ## Start the Next.js development server.
	$(PNPM) --filter @ai-travel/web dev

dev-api: ## Start the FastAPI development server.
	$(VENV)/bin/python -m uvicorn travel_planner.main:app --app-dir $(API_DIR)/src --reload

build: ## Build every package that exposes a build script.
	$(PNPM) --recursive --if-present build

lint: ## Run frontend and backend linters.
	$(PNPM) --recursive --if-present lint
	$(VENV)/bin/ruff check $(API_DIR)

typecheck: ## Run frontend and backend static type checks.
	$(PNPM) --recursive --if-present typecheck
	$(VENV)/bin/mypy $(API_DIR)/src $(API_DIR)/tests

test: ## Run frontend, shared-package, and backend tests.
	$(PNPM) --recursive --if-present test
	$(VENV)/bin/pytest $(API_DIR)/tests

structure: ## Verify the monorepo skeleton and configuration boundaries.
	bash scripts/check-structure.sh

check: structure lint typecheck test build ## Run all local quality gates.

clean: ## Remove only generated local build and test output.
	$(PNPM) --recursive --if-present clean
	$(VENV)/bin/python -m coverage erase 2>/dev/null || true
