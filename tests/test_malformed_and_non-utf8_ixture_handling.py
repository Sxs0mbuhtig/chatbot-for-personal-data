from __future__ import annotations

import json
from pathlib import Path

import conftest as km_conftest
import pytest

MALFORMED_AND_NON_UTF8_FIXTURES: list[
    tuple[str, bytes, type[BaseException] | tuple[type[BaseException], ...]]
] = [
    (
        "truncated_json_object",
        b'{"outcome": "permitted", "entries": [',
        json.JSONDecodeError,
    ),
    (
        "unquoted_key_and_trailing_comma",
        b'{outcome: "permitted",}',
        json.JSONDecodeError,
    ),
    ("empty_file", b"", (json.JSONDecodeError, ValueError)),
    ("invalid_utf8_sequence", b"\xff\xfe\xfd\x80", UnicodeDecodeError),
    ("lone_continuation_byte", b'{"headword": "\x81\x82"}', UnicodeDecodeError),
]


def _load_fixture_file(path: Path) -> object:
    for loader_name in ("load_json_fixture", "load_fixture_json", "read_fixture_file"):
        loader = getattr(km_conftest, loader_name, None)
        if callable(loader):
            return loader(path)
    raw_text = path.read_text(encoding="utf-8")
    return json.loads(raw_text)


@pytest.mark.parametrize(
    ("case_label", "raw_bytes", "expected_exc"),
    MALFORMED_AND_NON_UTF8_FIXTURES,
    ids=[label for label, _, _ in MALFORMED_AND_NON_UTF8_FIXTURES],
)
def test_malformed_or_non_utf8_json_fixture_raises_explicit_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case_label: str,
    raw_bytes: bytes,
    expected_exc: type[BaseException] | tuple[type[BaseException], ...],
) -> None:
    bad_fixture_path = tmp_path / f"{case_label}.json"
    bad_fixture_path.write_bytes(raw_bytes)

    for attr_name in ("FIXTURES_DIR", "fixtures_dir"):
        if hasattr(km_conftest, attr_name):
            current_val = getattr(km_conftest, attr_name)
            if not callable(current_val):
                monkeypatch.setattr(km_conftest, attr_name, tmp_path)

    with pytest.raises(expected_exc):
        _load_fixture_file(bad_fixture_path)
