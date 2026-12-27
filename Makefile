.PHONY: setup drill live check eval build vercel-build vercel-migrate
SERVE = uv run uvicorn firelens.api:create_app --factory --port 8000

setup:
	uv sync --extra dev
	npm --prefix web ci
build:
	npm --prefix web run build
drill: build
	FIRELENS_SOURCE=drill $(SERVE)
live: build
	FIRELENS_SOURCE=live $(SERVE)
eval:
	uv run python -m evals.run
# Everything CI runs, from a clean checkout.
check: setup build eval
	uv run ruff check .
	uv run mypy
	uv run python evals/make_drills.py
	git diff --exit-code -- server/firelens/data
	uv run pytest -q
	npm --prefix web test

# Vercel's build step (vercel.json). The migrations come last, and a failure stops the deployment.
vercel-build: build vercel-migrate
vercel-migrate:
	@if [ -z "$$DATABASE_URL" ]; then echo "DATABASE_URL is not set: skipping migrations."; else set -e; \
	  command -v uv >/dev/null || { python3 -m venv /tmp/uv && /tmp/uv/bin/pip install -q uv && PATH="/tmp/uv/bin:$$PATH"; }; \
	  UV_PROJECT_ENVIRONMENT=/tmp/firelens-migrate uv run --frozen --no-dev python -m firelens.db migrate; fi
