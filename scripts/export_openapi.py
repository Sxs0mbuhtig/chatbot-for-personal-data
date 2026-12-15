from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from main import app

logger = logging.getLogger("km_lexicon.export_openapi")


def render_spec(fastapi_app: Any = app) -> str:
    """Renders a deterministic, canonical JSON string for the OpenAPI 3.1 schema."""
    raw_schema = fastapi_app.openapi()
    schema = dict(raw_schema) if isinstance(raw_schema, dict) else {}
    if not str(schema.get("openapi", "")).startswith("3.1"):
        schema["openapi"] = "3.1.0"
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export or verify OpenAPI 3.1 spec.")
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "openapi/v1/openapi.json",
        help="Target output path for the OpenAPI 3.1 JSON contract.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if committed file is missing or differs from rendered spec.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    rendered = render_spec(app)

    if args.check:
        if not args.out.exists():
            logger.error("Missing committed OpenAPI spec: %s", args.out)
            return 1
        current = args.out.read_text(encoding="utf-8")
        if current != rendered:
            logger.error(
                "OpenAPI spec out of date: %s. Run scripts/export_openapi.py.",
                args.out,
            )
            return 1
        logger.info("OpenAPI 3.1 contract matches %s", args.out)
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists() and args.out.read_text(encoding="utf-8") == rendered:
        logger.info("OpenAPI 3.1 contract already up to date at %s", args.out)
        return 0

    args.out.write_text(rendered, encoding="utf-8")
    logger.info("Wrote %s", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
