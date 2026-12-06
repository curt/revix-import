VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup test lint format typecheck check mutate

setup:
	python3.14 -m venv $(VENV)
	$(BIN)/pip install -e '.[dev]'

test:
	$(BIN)/pytest --cov=revix_import --cov-report=term-missing --cov-fail-under=90

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .

typecheck:
	$(BIN)/mypy

check: lint typecheck test

mutate:
	$(BIN)/mutmut run --max-children 4  # more workers make the database tests time out
