# Omni — local dev shortcuts.
#
# `make help` for the full list. Most-used:
#   make smoke        # fast check (no deps), <2s
#   make test         # full pytest (needs deps installed)
#   make up / down    # docker-compose stack
#   make seed         # first-run: create dev Org and print a JWT

.DEFAULT_GOAL := help

PY ?= python3
PIP ?= pip
VENV ?= .venv

# --- environment --------------------------------------------------------- #

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

.PHONY: venv
venv: ## Create local virtualenv
	$(PY) -m venv $(VENV)
	@echo "  → source $(VENV)/bin/activate"

.PHONY: install
install: ## pip install -e .[dev]
	$(PIP) install -U pip
	$(PIP) install -e ".[dev]"

# --- testing ------------------------------------------------------------- #

.PHONY: smoke
smoke: ## Run stdlib-only smoke (25 cases) + source invariants. No deps.
	$(PY) tests/smoke_v2.py

.PHONY: real
real: ## Run REAL engine.py via sys.modules stubs (33 cases). No deps.
	$(PY) tests/run_real_engine.py

.PHONY: test
test: ## Full pytest, no DB. Requires: make install
	pytest tests/test_permissions.py -v

.PHONY: itest
itest: ## Integration tests (cross-tenant isolation). Requires running PG.
	RUN_DB_TESTS=1 pytest tests/test_tenant_isolation.py -v

.PHONY: test-all
test-all: smoke real test itest ## Run every test layer

.PHONY: report
report: ## Run all no-dep tests and write HTML+JSON report to outputs/
	$(PY) ../verify_all.py --html ../omni-verification-report.html --json ../omni-verification-report.json

# --- docker-compose ------------------------------------------------------ #

.PHONY: up
up: ## docker compose up -d (Postgres + API)
	docker compose up -d
	@echo "  API → http://localhost:8000   (logs: make logs)"

.PHONY: down
down: ## docker compose down
	docker compose down

.PHONY: nuke
nuke: ## docker compose down -v (also wipes DB)
	docker compose down -v

.PHONY: logs
logs: ## Tail API logs
	docker compose logs -f api

.PHONY: psql
psql: ## Open psql shell to dev DB
	docker compose exec postgres psql -U omni -d omni

# --- DB ------------------------------------------------------------------ #

.PHONY: db-up
db-up: ## Start only Postgres (no API)
	docker compose up -d postgres
	@docker compose exec postgres pg_isready -U omni

.PHONY: migrate
migrate: ## Run alembic upgrade head
	alembic upgrade head

.PHONY: revision
revision: ## alembic revision -m "<msg>"   (use NAME=...)
	alembic revision -m "$(NAME)"

.PHONY: seed
seed: ## Create a dev Org/User and print a JWT
	$(PY) -m omni.cli seed --org-name "Acme Dev" --owner-email dev@acme.local || true
	@echo "  ──── JWT ────"
	@$(PY) -m omni.cli mint-token --user-email dev@acme.local

.PHONY: seed-demo
seed-demo: ## Populate full demo data (Acme + Globex, 9 users, 30+ files)
	$(PY) -m omni.cli seed-demo

# --- run ----------------------------------------------------------------- #

.PHONY: run
run: ## Run API locally (uvicorn --reload)
	uvicorn omni.main:app --reload --host 0.0.0.0 --port 8000

# --- maintenance --------------------------------------------------------- #

.PHONY: fmt
fmt: ## Format code (ruff format)
	ruff format omni/ tests/

.PHONY: lint
lint: ## Lint (ruff)
	ruff check omni/ tests/

.PHONY: clean
clean: ## Remove caches and build artifacts
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type d -name '*.egg-info' -prune -exec rm -rf {} +
	rm -rf .pytest_cache .ruff_cache .mypy_cache build dist
