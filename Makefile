# Developer tasks. The environment is managed by uv; see README.
UV ?= uv
PYTEST_ARGS ?=

.DEFAULT_GOAL := help

.PHONY: help sync lock run test test-x11 lint fmt fmt-check check clean

help: ## Show these targets
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  %-12s %s\n", $$1, $$2}'

sync: ## Create/update .venv from pyproject.toml and uv.lock
	$(UV) sync --group dev

lock: ## Re-resolve uv.lock
	$(UV) lock

run: ## Start the desktop app
	$(UV) run linmacro

test: ## Run the test suite (offscreen)
	QT_QPA_PLATFORM=offscreen $(UV) run pytest -q $(PYTEST_ARGS)

test-x11: ## Run the real-input X11 tests (needs Xvfb and xdotool)
	MACRO_TOOL_X11=1 xvfb-run -a $(UV) run pytest -q tests/test_x11.py

lint: ## Ruff lint
	$(UV) run ruff check src tests

fmt: ## Ruff format (writes changes)
	$(UV) run ruff format src tests

fmt-check: ## Ruff format check (no writes)
	$(UV) run ruff format --check src tests

check: lint fmt-check test ## Lint, format check and tests

clean: ## Remove caches and the virtual environment
	rm -rf .venv .pytest_cache .ruff_cache build dist *.egg-info src/*.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
