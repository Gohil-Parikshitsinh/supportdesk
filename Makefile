.PHONY: up down migrate test lint typecheck gen-api seed logs eval-retrieval web-test e2e widget-build widget-size screenshots eval-unit-tests eval-smoke eval-bootstrap eval eval-judge-agreement

# Wave 3 (W3A-003, fix round 1): every `uv run` below passes `--frozen`.
# `worker/pyproject.toml`'s `[tool.uv.sources]`/`[[tool.uv.index]]` (the
# CPU-only PyTorch wheel index) can't be resolved against `uv.lock` in
# any environment that can't reach download.pytorch.org -- without
# `--frozen`, a bare `uv run` first tries to re-resolve/sync the
# workspace against it and fails outright, breaking every target below
# (not just a rebuild) in exactly this kind of network-restricted
# environment. `--frozen` matches the convention the root Dockerfile and
# CI's own initial `uv sync --frozen` already use: trust the committed
# lockfile, never touch the network to re-resolve it.

up:
	docker compose up -d --build

down:
	docker compose down

migrate:
	cd api && uv run --frozen alembic upgrade head

test:
	cd api && uv run --frozen pytest

lint:
	cd api && uv run --frozen ruff check app tests
	cd worker && uv run --frozen ruff check worker
	cd web && pnpm run lint

typecheck:
	cd api && uv run --frozen mypy app
	cd worker && uv run --frozen mypy worker
	cd web && pnpm run typecheck

gen-api:
	cd api && uv run --frozen python scripts/export_openapi.py
	cd web && pnpm run gen:api

seed:
	set -a; [ -f .env ] && . ./.env; set +a; \
	cd api && uv run --frozen python scripts/seed.py

logs:
	docker compose logs -f

# --- Phase 1 ---
eval-retrieval:
	cd api && uv run --frozen python ../eval/retrieval/run_eval.py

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
	cd api && uv run --frozen pytest ../eval/agent/tests -v

eval-smoke: eval-unit-tests
	cd api && uv run --frozen pytest tests/test_eval_smoke.py -v

eval-bootstrap:
	set -a; [ -f .env ] && . ./.env; set +a; \
	cd api && uv run --frozen python ../eval/agent/bootstrap.py

eval:
	cd api && uv run --frozen python ../eval/agent/runner.py

eval-judge-agreement:
	cd api && uv run --frozen python ../eval/agent/judge_agreement.py
