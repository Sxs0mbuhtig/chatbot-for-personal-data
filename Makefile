.PHONY: help run test format lint clean

help:
	@echo "km_lexicon development commands:"
	@echo "  make run     - Start the FastAPI development server with reload"
	@echo "  make test    - Run pytest suite with coverage analysis"
	@echo "  make format  - Format code using black"
	@echo "  make lint    - Check code formatting and linting"
	@echo "  make clean   - Remove cache, coverage, and build artifacts"

run:
	uvicorn main:app --reload --host 0.0.0.0 --port 8000

test:
	PYTHONPATH=. pytest tests/ -v --cov=.

format:
	black .

lint:
	black --check .

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	rm -rf .pytest_cache .coverage htmlcov .ruff_cache .mypy_cache
