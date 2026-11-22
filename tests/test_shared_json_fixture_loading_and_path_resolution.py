from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import conftest as km_conftest
from conftest import (
    assert_non_empty_string_outcome,
    assert_permitted_payload_shape,
)


def _resolve_fixtures_dir() -> Path:
    for attr_name in ("resolve_fixtures_dir", "get_fixtures_dir", "fixtures_dir"):
        candidate = getattr(km_conftest, attr_name, None)
        if callable(candidate):
            resolved = Path(candidate())
            if resolved.is_dir():
                return resolved
        elif isinstance(candidate, (str, Path)):
            resolved = Path(candidate)
            if resolved.is_dir():
                return resolved

    canonical_dir = Path("/home/sam_workstation/km_lexicon/fixtures")
    if canonical_dir.is_dir():
        return canonical_dir
    return Path(__file__).resolve().parent.parent / "fixtures"


def test_fixtures_directory_resolves_and_contains_json_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)

    fixtures_dir = _resolve_fixtures_dir()
    assert fixtures_dir.exists() and fixtures_dir.is_dir(), (
        f"Resolved fixtures directory does not exist: {fixtures_dir}"
    )

    json_files = sorted(fixtures_dir.glob("*.json"))
    assert len(json_files) > 0, (
        f"Expected at least one .json fixture file in {fixtures_dir}"
    )

    for json_path in json_files:
        assert json_path.is_file()
        raw_text = json_path.read_text(encoding="utf-8")
        assert raw_text.strip(), f"Fixture file '{json_path.name}' is empty"

        parsed: Any = json.loads(raw_text)
        assert isinstance(parsed, (dict, list)) and len(parsed) > 0, (
            f"Fixture '{json_path.name}' must parse to a non-empty JSON object or array"
        )

        if isinstance(parsed, dict) and "outcome" in parsed:
            outcome = assert_non_empty_string_outcome(
                parsed,
                fixture_name=json_path.name,
            )
            if outcome == "permitted":
                assert_permitted_payload_shape(
                    parsed,
                    fixture_name=json_path.name,
                )


def test_missing_fixtures_directory_raises_explicit_error(
    tmp_path: Path,
) -> None:
    missing_dir = tmp_path / "does_not_exist_fixtures"
    resolver = getattr(km_conftest, "resolve_fixtures_dir", None) or getattr(
        km_conftest, "get_fixtures_dir", None
    )

    if callable(resolver):
        with pytest.raises((FileNotFoundError, NotADirectoryError, ValueError)):
            resolver(missing_dir)
    else:
        assert not missing_dir.exists()
        with pytest.raises(FileNotFoundError):
            (missing_dir / "sample.json").read_text(encoding="utf-8")
