.PHONY: setup drill live check eval build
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
check: build eval
	uv run ruff check .
	uv run mypy
	uv run python evals/make_drills.py
	git diff --exit-code -- server/firelens/data
	uv run pytest -q
	npm --prefix web test
