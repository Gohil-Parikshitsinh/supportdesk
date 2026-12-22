.PHONY: up down migrate test lint typecheck gen-api seed logs eval-retrieval

up:
	docker compose up -d --build

down:
	docker compose down

migrate:
	cd api && uv run alembic upgrade head

test:
	cd api && uv run pytest

lint:
	cd api && uv run ruff check app tests
	cd worker && uv run ruff check worker
	cd web && pnpm run lint

typecheck:
	cd api && uv run mypy app
	cd worker && uv run mypy worker
	cd web && pnpm run typecheck

gen-api:
	cd api && uv run python scripts/export_openapi.py
	cd web && pnpm run gen:api

seed:
	set -a; [ -f .env ] && . ./.env; set +a; \
	cd api && uv run python scripts/seed.py

logs:
	docker compose logs -f

# --- Phase 1 ---
eval-retrieval:
	cd api && uv run python ../eval/retrieval/run_eval.py
