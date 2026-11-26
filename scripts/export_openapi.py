#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from main import app  # noqa: E402


def render_spec() -> str:
    schema = app.openapi()
    if not str(schema.get("openapi", "")).startswith("3.1"):
        schema["openapi"] = "3.1.0"
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export or verify OpenAPI 3.1 spec.")
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "openapi/v1/openapi.json",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if committed file differs",
    )
    args = parser.parse_args()

    rendered = render_spec()
    if args.check:
        if not args.out.exists():
            print(f"Missing committed OpenAPI spec: {args.out}", file=sys.stderr)
            return 1
        current = args.out.read_text(encoding="utf-8")
        if current != rendered:
            print(f"OpenAPI spec out of date: {args.out}. Run export script.", file=sys.stderr)
            return 1
        print(f"OpenAPI 3.1 contract matches {args.out}")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rendered, encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
