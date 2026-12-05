PYTHON ?= python
PORT ?= 8000
PYTEST_ARGS ?= -q
COV_MIN ?= 85

export PYTHONPATH := $(CURDIR)/engine/src$(if $(PYTHONPATH),:$(PYTHONPATH))

.DEFAULT_GOAL := help
.PHONY: help install test lint cov goldens widget widget-test widget-check demo docker ci

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

install: ## Install pinned Python dev deps and the widget's npm deps
	$(PYTHON) -m pip install -r requirements-dev.txt
	cd widget && npm ci

test: ## Run engine + API tests
	$(PYTHON) -m pytest engine/tests api/tests $(PYTEST_ARGS)

lint: ## Run ruff over engine, api and ingestion
	$(PYTHON) -m ruff check engine api ingestion

cov: ## Run tests with coverage (fails under COV_MIN%)
	$(PYTHON) -m pytest engine/tests api/tests $(PYTEST_ARGS) \
		--cov=besscalc --cov-report=term-missing --cov-fail-under=$(COV_MIN)

goldens: ## Re-baseline golden regression outputs (review the diff!)
	$(PYTHON) engine/tests/update_goldens.py

widget: ## Type-check, unit-test and build widget/dist/widget.js
	cd widget && npx tsc --noEmit && npm test && npm run build

widget-test: ## Run widget unit tests (Vitest)
	cd widget && npm test

widget-check: widget ## Build the widget and fail if the committed bundle is stale
	git diff --exit-code -- widget/dist/widget.js

demo: ## Serve the API on PORT; /demo page expects the default 8000
	$(PYTHON) -m uvicorn api.main:app --reload --port $(PORT)

docker: ## Build the bess-calc Docker image
	docker build -t bess-calc .

ci: lint cov widget-check ## Run the same checks as CI
