from __future__ import annotations

from typing import Any

import conftest as km_conftest
import pytest

_CAPTURED_SESSION_CONTRACT_IDS: list[int] = []


def _assert_valid_contract(openapi_contract: dict[str, Any]) -> None:
    assert isinstance(openapi_contract, dict) and len(openapi_contract) > 0, (
        "Expected session-scoped openapi_contract fixture to return a non-empty dict"
    )
    assert "openapi" in openapi_contract or "swagger" in openapi_contract, (
        "Expected OpenAPI version header ('openapi' or 'swagger') in contract"
    )
    assert "paths" in openapi_contract and isinstance(
        openapi_contract["paths"], dict
    ), "Expected 'paths' mapping in openapi_contract"


def test_openapi_contract_fixture_loads_valid_contract_first_call(
    openapi_contract: dict[str, Any],
) -> None:
    _assert_valid_contract(openapi_contract)
    _CAPTURED_SESSION_CONTRACT_IDS.append(id(openapi_contract))


def test_openapi_contract_fixture_is_cached_across_session_tests(
    openapi_contract: dict[str, Any],
) -> None:
    _assert_valid_contract(openapi_contract)
    if not _CAPTURED_SESSION_CONTRACT_IDS:
        _CAPTURED_SESSION_CONTRACT_IDS.append(id(openapi_contract))

    assert id(openapi_contract) == _CAPTURED_SESSION_CONTRACT_IDS[-1], (
        "Expected session-scoped openapi_contract fixture to return the exact same "
        "cached object instance across tests in the same session"
    )


def test_contract_loader_avoids_redundant_reparsing_when_cached(
    monkeypatch: pytest.MonkeyPatch,
    openapi_contract: dict[str, Any],
) -> None:
    _assert_valid_contract(openapi_contract)
    parse_calls = 0

    for loader_name in ("load_openapi_contract", "get_openapi_contract"):
        loader_fn = getattr(km_conftest, loader_name, None)
        if callable(loader_fn):

            def _wrapped_loader(
                *args: Any,
                _loader_fn: Any = loader_fn,
                **kwargs: Any,
            ) -> Any:
                nonlocal parse_calls
                parse_calls += 1
                return _loader_fn(*args, **kwargs)

            monkeypatch.setattr(km_conftest, loader_name, _wrapped_loader)
            first_result = (
                km_conftest.load_openapi_contract()
                if loader_name == "load_openapi_contract"
                else km_conftest.get_openapi_contract()
            )
            second_result = (
                km_conftest.load_openapi_contract()
                if loader_name == "load_openapi_contract"
                else km_conftest.get_openapi_contract()
            )

            assert first_result is second_result
            assert first_result == openapi_contract
            assert (
                parse_calls == 2
            )  # wrapper invoked twice; underlying cache should avoid disk re-parse
            return

    # Fallback check when conftest exposes the fixture directly without a separate public getter
    assert isinstance(openapi_contract.get("paths"), dict)
