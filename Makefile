# Makefile for djangovue project
# A task runner: every recipe shells out to uv (Python) or npm (frontend).

SHELL := /bin/bash
.DEFAULT_GOAL := help
.NOTPARALLEL:

# Django loads .env itself (see djangovue/settings.py), so make only has to
# make sure the file exists. Variables exported here - or by CI, docker run, or
# the shell - still win over it, which is how the DJANGO_VITE_DEV_MODE override
# below works.
.env:
	cp .env.example $@

# Targets that shell out to uv all depend on the guards below. `run` and `e2e`
# name them in their own rules instead, so they are checked before the frontend
# is built.
UV_TARGETS := install migrate makemigrations shell lint lint-fix format \
              check typecheck conventions-check test status collectstatic superuser
$(UV_TARGETS): ensure-uv .env

# Targets that must render templates against the built manifest rather than
# the Vite dev server. Prerequisites inherit this, so frontend-build sees it too.
run e2e check test: export DJANGO_VITE_DEV_MODE := 0

.PHONY: help ensure-uv setup install run migrate makemigrations shell superuser \
        collectstatic status test e2e check lint lint-fix format typecheck \
        conventions-check shell-check dockerfile-check verify \
        frontend-install frontend-dev frontend-watch frontend-preview frontend-build \
        prod-build docker-build docker-smoke docker-run docker-dev clean clean-all

help: ## Show this help message
	@printf "Django + Vue commands\n\n"
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(firstword $(MAKEFILE_LIST)) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-18s %s\n", $$1, $$2}'

ensure-uv:
	@command -v uv >/dev/null 2>&1 || { echo "Install uv: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }

# Setup
setup: .env install frontend-install migrate ## Create .env, install dependencies, migrate

install: ## Install Python dependencies
	uv sync --extra dev

# Django
run: ensure-uv .env frontend-build ## Start Django with built frontend assets on a single port
	@echo "Django binds to 0.0.0.0:8000."
	@echo "In a dev container or Codespaces, open the forwarded port URL from the Ports tab."
	@echo "From inside the container, the app is available at http://127.0.0.1:8000/."
	uv run manage runserver 0.0.0.0:8000

migrate: ## Run Django migrations
	uv run manage migrate

makemigrations: ## Create new Django migrations
	uv run manage makemigrations

shell: ## Start Django shell
	uv run manage shell

superuser: ## Create Django superuser
	uv run manage createsuperuser

collectstatic: ## Collect static files
	uv run manage collectstatic --noinput

status: ## Show project status and environment info
	@echo "Project status"
	@echo "Python version: $$(uv run python --version)"
	@echo "UV version: $$(uv --version)"
	@echo "Django version: $$(uv run python -c 'import django; print(django.get_version())')"
	@echo "Virtual environment: $$(test -d .venv && echo present || echo missing)"
	@echo "Dependencies: $$(test -f uv.lock && echo locked || echo missing)"
	@echo "Node.js: $$(command -v node >/dev/null 2>&1 && node --version || echo missing)"
	@echo "NPM packages: $$(test -d node_modules && echo installed || echo missing)"

# Checks
check: ## Run Django system and migration checks
	uv run manage check
	uv run manage makemigrations --check --dry-run

test: ## Run Django tests
	uv run manage test

e2e: ensure-uv .env frontend-build ## Run end-to-end checks (server boot, Vite dev mode)
	uv run manage migrate
	uv run python scripts/e2e_server_smoke.py
	uv run python scripts/e2e_vite_dev_check.py

lint: ## Run linter and format check (ruff)
	uv run ruff check .
	uv run ruff format --check .

lint-fix: ## Run linter with auto-fix
	uv run ruff check --fix .

format: ## Format code (ruff)
	uv run ruff format .

typecheck: ## Run static type checking with mypy
	uv run mypy

conventions-check: ## Check AGENTS.md Python and documentation conventions
	uv run python scripts/check_conventions.py

# Lint repository shell scripts with shellcheck. Requires shellcheck on PATH;
# CI runs this in the static-checks job.
shell-check: ## Lint shell scripts with shellcheck
	@command -v shellcheck >/dev/null || { echo "error: shellcheck not found on PATH (install via your package manager, e.g. 'apt-get install shellcheck' or 'brew install shellcheck')" >&2; exit 1; }
	@shopt -s nullglob; scripts=(scripts/*.sh); \
	if [ "$${#scripts[@]}" -eq 0 ]; then echo "error: no scripts/*.sh files found" >&2; exit 1; fi; \
	shellcheck "$${scripts[@]}"

# Check Dockerfile for digest-pinned external FROM images, non-root runtime
# USER, and hadolint rules. Requires hadolint when CI=true; skips with an
# install hint locally if hadolint is not on PATH.
dockerfile-check: ## Validate Dockerfile invariants and run hadolint
	./scripts/check_dockerfile.sh
	./scripts/check_dockerfile_test.sh
	@if command -v hadolint >/dev/null 2>&1; then \
		hadolint Dockerfile; \
	elif [ "$${CI:-}" = "true" ]; then \
		echo "error: hadolint is required when CI=true" >&2; \
		exit 1; \
	else \
		echo "warning: hadolint not found on PATH; skipping hadolint check (install: https://github.com/hadolint/hadolint/releases)"; \
	fi

# Builds the frontend up front: `check` and `test` render templates against the
# manifest, so on a clean checkout they fail without it (CI builds separately).
verify: ensure-uv .env frontend-build ## Run lint, static checks, tests, and e2e used in CI
	$(MAKE) lint typecheck conventions-check dockerfile-check check test e2e

# Frontend
frontend-install: ## Install Node.js dependencies
	npm ci

frontend-dev: ## Start Vite development server
	npm run dev

frontend-watch: ## Watch frontend files for changes
	npm run watch

frontend-preview: ## Preview production build
	npm run preview

BUILD_ARTIFACTS := frontend/dist frontend/dist/.vite/manifest.json

frontend-build: ## Build frontend for production
	npm run build
	@for artifact in $(BUILD_ARTIFACTS); do \
		test -e "$$artifact" || { echo "Frontend build failed - no $$artifact found" >&2; exit 1; }; \
	done

# Production
prod-build: install frontend-build collectstatic ## Build for production

docker-build: ## Build Docker image
	docker build -t djangovue:latest .

# Plain python3: the script uses only the standard library, so the CI job that
# runs it needs neither uv nor the project's dependencies.
docker-smoke: docker-build ## Run the built image and check it serves the app
	python3 scripts/e2e_docker_smoke.py

# The image carries no .env (.dockerignore keeps it out), so configuration is
# passed in. DJANGO_VITE_DEV_MODE is forced off because the image serves the
# assets it built - the -e flag beating the file is the precedence rule at work.
# /app is read-only inside the container and no database volume is mounted here,
# so DB writes need DATABASE_URL in .env or a /data volume (see README.md).
docker-run: .env docker-build ## Build and run Docker container
	docker run --rm --env-file .env -e DJANGO_VITE_DEV_MODE=0 -p 8000:8000 djangovue:latest

docker-dev: .env ## Run development environment in Docker
	docker compose up --build

# Cleanup
clean: ## Clean up generated files
	find . -type d \( -name __pycache__ -o -name '*.egg-info' \) -prune -exec rm -rf {} +
	rm -rf frontend/dist/ staticfiles/

# The lock files are committed and stay: `make setup` reinstalls the exact
# versions they pin.
clean-all: clean ## Clean everything including installed dependencies
	rm -rf .venv/ node_modules/
