from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

import conftest as km_conftest
from conftest import (
    assert_non_empty_string_outcome,
    assert_permitted_payload_shape,
)


def _project_root() -> Path:
    conftest_path = Path(km_conftest.__file__).resolve()
    if conftest_path.parent.name == "tests":
        return conftest_path.parent.parent
    return conftest_path.parent


def test_core_conftest_fixtures_and_helpers_initialize(
    client: TestClient,
    db_session_isolation: Session,
    openapi_contract: dict[str, Any],
) -> None:
    assert isinstance(client, TestClient)
    assert isinstance(db_session_isolation, Session)
    assert isinstance(openapi_contract, dict) and bool(openapi_contract)
    assert "paths" in openapi_contract and isinstance(openapi_contract["paths"], dict)

    row_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    assert isinstance(row_count, int) and row_count >= 0

    outcome = assert_non_empty_string_outcome(
        {"outcome": "permitted"},
        fixture_name="smoke_permitted_envelope",
    )
    assert outcome == "permitted"

    assert_permitted_payload_shape(
        {
            "outcome": "permitted",
            "sanitized_query": "computer",
            "entries": [],
        },
        fixture_name="smoke_permitted_payload",
    )


def test_tests_directory_discovers_suite_cleanly() -> None:
    root = _project_root()
    tests_dir = root / "tests"
    assert tests_dir.is_dir(), f"Expected tests directory at {tests_dir}"

    test_files = sorted(tests_dir.glob("test_*.py"))
    assert len(test_files) > 0, f"Expected test_*.py modules inside {tests_dir}"

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-o",
            "addopts=",
            str(tests_dir),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )

    if completed.returncode != 0:
        pytest.fail(
            f"pytest --collect-only failed (exit {completed.returncode}):\n"
            f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}",
            pytrace=False,
        )

    collected_lines = [
        line.strip()
        for line in completed.stdout.splitlines()
        if line.strip().startswith("tests/") and "::test_" in line
    ]
    if not collected_lines:
        collected_lines = [
            line.strip()
            for line in completed.stdout.splitlines()
            if "<Function " in line or "<Coroutine " in line
        ]
    assert len(collected_lines) > 0, (
        f"Expected collected test items under {tests_dir}, got output:\n{completed.stdout}"
    )
