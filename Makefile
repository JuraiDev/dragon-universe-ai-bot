# Dragon Universe AI Automation System — Development Makefile
# ============================================================

.PHONY: install test test-cov lint format clean run dashboard calibrate

PYTHON ?= python
PIP    ?= $(PYTHON) -m pip

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

install:
	$(PIP) install -e ".[dev]"

install-all:
	$(PIP) install -e ".[all]"

# ---------------------------------------------------------------------------
# Testing
# ---------------------------------------------------------------------------

test:
	pytest -v --tb=short

test-cov:
	pytest --cov=vision --cov=brain --cov=knowledge --cov=input --cov=server_intel --cov=core --cov-report=term-missing --cov-report=html

test-fast:
	pytest -v --tb=short -m "not slow"

# ---------------------------------------------------------------------------
# Linting & formatting
# ---------------------------------------------------------------------------

lint:
	ruff check vision/ brain/ knowledge/ input/ server_intel/ core/ tests/
	mypy vision/ brain/ knowledge/ input/ server_intel/ core/

format:
	black .
	ruff check . --fix

format-check:
	black --check .
	ruff check vision/ brain/ knowledge/ input/ server_intel/ core/ tests/

# ---------------------------------------------------------------------------
# Type checking
# ---------------------------------------------------------------------------

type-check:
	mypy vision/ brain/ knowledge/ input/ server_intel/ core/

# ---------------------------------------------------------------------------
# Pre-commit hooks
# ---------------------------------------------------------------------------

pre-commit:
	pre-commit run --all-files

# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

run:
	$(PYTHON) du_bot.py

run-debug:
	$(PYTHON) du_bot.py --debug

run-no-llm:
	$(PYTHON) du_bot.py --no-llm

dashboard:
	streamlit run dashboard/app.py

calibrate:
	$(PYTHON) tools/calibrate.py

# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------

clean:
	rm -rf build/
	rm -rf dist/
	rm -rf *.egg-info/
	rm -rf htmlcov/
	rm -rf .coverage
	rm -rf .mypy_cache/
	rm -rf .pytest_cache/
	rm -rf .ruff_cache/
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	find . -type f -name "*.pyo" -delete
	find . -type f -name ".coverage.*" -delete

# ---------------------------------------------------------------------------
# Build & distribution
# ---------------------------------------------------------------------------

build:
	$(PYTHON) -m build

dist: clean build

# ---------------------------------------------------------------------------
# Release helpers
# ---------------------------------------------------------------------------

bump-patch:
	bump-my-version bump patch

bump-minor:
	bump-my-version bump minor

bump-major:
	bump-my-version bump major
