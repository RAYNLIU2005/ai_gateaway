.PHONY: install hooks check check-backend check-frontend coverage coverage-backend coverage-frontend integration serve-backend serve-frontend

install:
	cd backend && uv sync --locked
	npm ci --prefix backend/swagger --ignore-scripts
	cd frontend && npm ci

hooks:
	git config --local core.hooksPath scripts/hooks

check: check-backend check-frontend

check-backend:
	cd backend && uv run --locked ruff format --check gateway tests ../scripts/*.py
	cd backend && uv run --locked ruff check gateway tests ../scripts/*.py
	cd backend && uv run --locked mypy gateway tests
	cd backend && uv run --locked pytest -q -m 'not integration'

check-frontend:
	cd frontend && npm run check

coverage: coverage-backend coverage-frontend

coverage-backend:
	cd backend && uv run --locked coverage erase
	cd backend && uv run --locked coverage run -m pytest -q -m 'not integration'
	python3 scripts/test-services.py sh -c 'cd backend && uv run --locked coverage run --append -m pytest -q -m integration'
	cd backend && uv run --locked coverage report

coverage-frontend:
	cd frontend && npm run coverage

integration:
	python3 scripts/test-services.py sh -c 'cd backend && uv run --locked pytest -q -m integration'

serve-backend:
	cd backend && uv run --locked uvicorn gateway.main:app --host 127.0.0.1 --port 8000 --limit-concurrency 64 --no-access-log

serve-frontend:
	cd frontend && npm run dev -- --host 127.0.0.1
