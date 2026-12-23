"""Writes the FastAPI app's OpenAPI schema to api/openapi.json.

Run via `make gen-api` (invoked as `uv run python scripts/export_openapi.py`
from api/). web/'s `pnpm gen:api` consumes this file to generate
web/src/api/schema.d.ts via openapi-typescript -- see docs/CONTRACTS.md.
"""

import json
from pathlib import Path

from app.main import app

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "openapi.json"


def main() -> None:
    schema = app.openapi()
    OUTPUT_PATH.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
