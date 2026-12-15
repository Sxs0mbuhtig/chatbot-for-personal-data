from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import conftest as km_conftest
import pytest
import yaml

INVALID_OPENAPI_CONTRACTS: list[tuple[str, dict[str, Any]]] = [
    (
        "missing_paths",
        {
            "openapi": "3.1.0",
            "info": {"title": "km_lexicon", "version": "1.0.0"},
            "components": {"schemas": {"DictionaryEntry": {"type": "object"}}},
        },
    ),
    (
        "none_paths",
        {
            "openapi": "3.1.0",
            "info": {"title": "km_lexicon", "version": "1.0.0"},
            "paths": None,
            "components": {"schemas": {"DictionaryEntry": {"type": "object"}}},
        },
    ),
    (
        "non_dict_paths",
        {
            "openapi": "3.1.0",
            "info": {"title": "km_lexicon", "version": "1.0.0"},
            "paths": ["/dictionary"],
            "components": {"schemas": {"DictionaryEntry": {"type": "object"}}},
        },
    ),
    (
        "missing_components",
        {
            "openapi": "3.1.0",
            "info": {"title": "km_lexicon", "version": "1.0.0"},
            "paths": {
                "/dictionary": {"get": {"responses": {"200": {"description": "OK"}}}}
            },
        },
    ),
    (
        "missing_components_schemas",
        {
            "openapi": "3.1.0",
            "info": {"title": "km_lexicon", "version": "1.0.0"},
            "paths": {
                "/dictionary": {"get": {"responses": {"200": {"description": "OK"}}}}
            },
            "components": {},
        },
    ),
    (
        "non_dict_components_schemas",
        {
            "openapi": "3.1.0",
            "info": {"title": "km_lexicon", "version": "1.0.0"},
            "paths": {
                "/dictionary": {"get": {"responses": {"200": {"description": "OK"}}}}
            },
            "components": {"schemas": ["DictionaryEntry"]},
        },
    ),
]


def _validate_contract_required_sections(contract: Any) -> None:
    for validator_name in (
        "validate_openapi_contract",
        "assert_valid_openapi_contract",
    ):
        validator_fn = getattr(km_conftest, validator_name, None)
        if callable(validator_fn):
            validator_fn(contract)
            return

    if not isinstance(contract, dict):
        raise TypeError("OpenAPI contract must be a dictionary")

    paths = contract.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise ValueError("OpenAPI contract must define a non-empty 'paths' mapping")

    components = contract.get("components")
    if not isinstance(components, dict):
        raise TypeError("OpenAPI contract must define a 'components' mapping")

    schemas = components.get("schemas")
    if not isinstance(schemas, dict) or not schemas:
        raise ValueError(
            "OpenAPI contract must define a non-empty 'components.schemas' mapping"
        )


@pytest.mark.parametrize(
    ("case_label", "invalid_contract"),
    INVALID_OPENAPI_CONTRACTS,
    ids=[label for label, _ in INVALID_OPENAPI_CONTRACTS],
)
def test_openapi_contract_missing_paths_or_components_schemas_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case_label: str,
    invalid_contract: dict[str, Any],
) -> None:
    spec_file = tmp_path / f"{case_label}.yaml"
    spec_file.write_text(
        yaml.safe_dump(invalid_contract, sort_keys=False), encoding="utf-8"
    )

    loaded = yaml.safe_load(spec_file.read_text(encoding="utf-8"))

    for attr_name in ("OPENAPI_CONTRACT_PATH", "openapi_contract_path"):
        if hasattr(km_conftest, attr_name) and not callable(
            getattr(km_conftest, attr_name)
        ):
            monkeypatch.setattr(km_conftest, attr_name, spec_file)

    with pytest.raises((ValueError, KeyError, TypeError, AssertionError)):
        _validate_contract_required_sections(loaded)


def test_json_formatted_contract_missing_schemas_is_rejected(
    tmp_path: Path,
) -> None:
    json_spec = tmp_path / "missing_schemas.json"
    json_spec.write_text(
        json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "km_lexicon", "version": "1.0.0"},
                "paths": {
                    "/dictionary": {
                        "get": {"responses": {"200": {"description": "OK"}}}
                    }
                },
                "components": {},
            }
        ),
        encoding="utf-8",
    )

    loaded_json = json.loads(json_spec.read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="components.schemas"):
        _validate_contract_required_sections(loaded_json)
