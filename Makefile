.PHONY: up down migrate test lint typecheck gen-api seed logs eval-retrieval web-test e2e widget-build widget-size screenshots eval-unit-tests eval-smoke eval-bootstrap eval eval-judge-agreement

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

# --- Phase 3 ---

web-test:
	cd web && pnpm run test

e2e:
	cd web && pnpm run e2e

widget-build:
	cd widget && pnpm run build

widget-size:
	cd widget && pnpm run size

screenshots:
	cd web && pnpm run screenshots

# --- Phase 6: evaluation ---
# See eval/agent/README.md. eval-unit-tests/eval-smoke need no live stack
# (in-process ASGI client); eval-bootstrap/eval need `make up` already
# running (a *freshly seeded* stack -- see eval/agent/bootstrap.py).

eval-unit-tests:
	cd api && uv run pytest ../eval/agent/tests -v

eval-smoke: eval-unit-tests
	cd api && uv run pytest tests/test_eval_smoke.py -v

eval-bootstrap:
	set -a; [ -f .env ] && . ./.env; set +a; \
	cd api && uv run python ../eval/agent/bootstrap.py

eval:
	cd api && uv run python ../eval/agent/runner.py

eval-judge-agreement:
	cd api && uv run python ../eval/agent/judge_agreement.py
