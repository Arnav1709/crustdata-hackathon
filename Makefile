.PHONY: setup dev test demo up e2e

setup:
	cd backend && uv sync
	cd frontend && npm install

dev:
	@trap 'kill 0' INT TERM; \
	(cd backend && DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib uv run uvicorn app.main:app --reload --reload-dir app --port 8000) & \
	(cd frontend && npm run dev) & \
	wait

test:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest -q
	cd frontend && npm run lint && npm run build

demo:
	cd backend && uv run python scripts/make_demo.py --files --preload

up:
	docker compose up --build

e2e:
	cd frontend && npx playwright test
