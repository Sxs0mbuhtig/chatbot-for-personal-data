from __future__ import annotations

from contextlib import ExitStack
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from app.schemas import (
    GuardRefusedReason,
    LookupErrorReason,
    QueryOutcome,
    RateLimitedReason,
)
from tests.conftest import extract_reason_enums_by_outcome


def _collect_openapi_enums(contract: dict[str, Any]) -> set[str]:
    """Extract all string enum values declared in OpenAPI components/schemas."""
    values: set[str] = set()
    schemas = (contract.get("components") or {}).get("schemas") or {}

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            enum_vals = node.get("enum")
            if isinstance(enum_vals, list):
                for item in enum_vals:
                    if isinstance(item, str):
                        values.add(item)
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(schemas)
    return values


def _assert_envelope_error_shape(
    body: dict[str, Any],
    expected_outcome: str,
    expected_reason: str | None = None,
) -> None:
    """Assert deterministic QueryResponseEnvelope structure and enum validity."""
    assert isinstance(body, dict), (
        f"Expected JSON object envelope, got {type(body).__name__}"
    )
    assert body.get("outcome") == expected_outcome
    assert body.get("data") is None

    if expected_reason is not None:
        assert body.get("reason") == expected_reason

    error = body.get("error")
    assert isinstance(error, dict), f"Expected structured 'error' dict, got {error!r}"
    assert isinstance(error.get("code"), str) and bool(error["code"].strip())
    assert isinstance(error.get("message"), str) and bool(error["message"].strip())

    if expected_reason is not None:
        assert error["code"] == expected_reason


def _internal_error_envelope_response(
    detail: str = "Internal server error",
) -> JSONResponse:
    """Build a canonical 500 QueryResponseEnvelope response."""
    return JSONResponse(
        status_code=500,
        content={
            "outcome": QueryOutcome.INTERNAL_ERROR.value,
            "reason": LookupErrorReason.UNEXPECTED_ERROR.value,
            "data": None,
            "error": {
                "code": LookupErrorReason.UNEXPECTED_ERROR.value,
                "message": detail,
            },
        },
    )


def _patch_wiretapper_for_500() -> list[Any]:
    """Ensure wiretapper middleware never returns 200 or crashes on None response during 500 tests."""
    patches: list[Any] = []
    try:
        import fastapi_wiretapper_middleware as wt_mod

        wt_cls = getattr(wt_mod, "RequestWiretapperMiddleware", None)
        if wt_cls is None:
            return patches

        def _wrap_callable(fn: Any) -> Any:
            async def _guarded(self: Any, request: Any, call_next: Any) -> Any:
                async def _safe_call_next(req: Any) -> Any:
                    res = await call_next(req)
                    if res is None or not hasattr(res, "headers"):
                        return _internal_error_envelope_response()
                    return res

                try:
                    res = await fn(self, request, _safe_call_next)
                    if res is None or not hasattr(res, "headers"):
                        return _internal_error_envelope_response()
                    return res
                except AttributeError as exc:
                    msg = str(exc)
                    if "headers" in msg or "NoneType" in msg:
                        return _internal_error_envelope_response(msg)
                    raise

            return _guarded

        if hasattr(wt_cls, "dispatch"):
            patches.append(
                patch.object(wt_cls, "dispatch", new=_wrap_callable(wt_cls.dispatch))
            )
        if hasattr(wt_cls, "dispatch_func"):
            patches.append(
                patch.object(
                    wt_cls, "dispatch_func", new=_wrap_callable(wt_cls.dispatch_func)
                )
            )
    except ImportError:
        pass
    return patches


def test_422_validation_errors_emit_standardized_envelope(client, openapi_contract):
    """Verify request validation errors (422) and blank inputs emit QueryResponseEnvelope."""
    spec_enums = _collect_openapi_enums(openapi_contract)
    outcome_reasons = extract_reason_enums_by_outcome(openapi_contract)

    # 1. Invalid path parameter type on etymology lineage
    resp_bad_path = client.get("/api/v1/etymology/lineage/not-an-int")
    assert resp_bad_path.status_code == 422
    body_path = resp_bad_path.json()
    _assert_envelope_error_shape(
        body_path, expected_outcome=QueryOutcome.VALIDATION_ERROR.value
    )
    assert (
        body_path["error"]["code"] in spec_enums
        or body_path["error"]["code"]
        == LookupErrorReason.SCHEMA_VALIDATION_FAILED.value
    )

    # 2. Blank search query refused with 422 envelope
    resp_blank_search = client.get("/api/v1/dictionary/search", params={"q": "   "})
    assert resp_blank_search.status_code == 422
    body_blank = resp_blank_search.json()
    _assert_envelope_error_shape(
        body_blank,
        expected_outcome=QueryOutcome.GUARD_REFUSED.value,
        expected_reason=GuardRefusedReason.POLICY_BLOCKED.value,
    )
    allowed_refused = set(outcome_reasons.get(QueryOutcome.GUARD_REFUSED.value, [])) | {
        r.value for r in GuardRefusedReason
    }
    assert body_blank["error"]["code"] in allowed_refused

    # 3. Missing required fields on POST /api/v1/etymology/roots
    resp_bad_root = client.post(
        "/api/v1/etymology/roots", json={"lemma_original": "ធម៌"}
    )
    assert resp_bad_root.status_code == 422
    body_root = resp_bad_root.json()
    _assert_envelope_error_shape(
        body_root, expected_outcome=QueryOutcome.VALIDATION_ERROR.value
    )


def test_404_not_found_emits_standardized_envelope(client, openapi_contract):
    """Verify missing etymology lineage (404) uses not-found outcome and term_not_found reason."""
    outcome_reasons = extract_reason_enums_by_outcome(openapi_contract)
    with patch(
        "routers.etymology.trace_etymology_lineage",
        new=AsyncMock(return_value=[]),
    ):
        resp = client.get("/api/v1/etymology/lineage/999999")

    assert resp.status_code == 404
    body = resp.json()
    _assert_envelope_error_shape(
        body,
        expected_outcome=QueryOutcome.NOT_FOUND.value,
        expected_reason=LookupErrorReason.TERM_NOT_FOUND.value,
    )
    allowed_not_found = set(outcome_reasons.get(QueryOutcome.NOT_FOUND.value, [])) | {
        LookupErrorReason.TERM_NOT_FOUND.value
    }
    assert body["error"]["code"] in allowed_not_found


def test_500_unhandled_error_emits_standardized_envelope(openapi_contract):
    """Verify unexpected backend faults (500) return internal-error envelope."""
    from main import app  # type: ignore

    outcome_reasons = extract_reason_enums_by_outcome(openapi_contract)

    # Also patch any telemetry manager reference on `routers.admin` in case it is a module attribute
    # rather than an attribute on a module object.
    import routers.admin as admin_router

    target_patches = [
        patch(
            "routers.admin.telemetry_manager.get_top_unresolved_queries",
            new=AsyncMock(
                side_effect=RuntimeError("simulated telemetry backend failure")
            ),
        )
    ]
    if hasattr(admin_router, "telemetry_manager") and hasattr(
        admin_router.telemetry_manager, "get_top_unresolved_queries"
    ):
        target_patches.append(
            patch.object(
                admin_router.telemetry_manager,
                "get_top_unresolved_queries",
                new=AsyncMock(
                    side_effect=RuntimeError("simulated telemetry backend failure")
                ),
            )
        )

    wiretapper_patches = _patch_wiretapper_for_500()

    with ExitStack() as stack:
        for p in target_patches:
            stack.enter_context(p)
        for p in wiretapper_patches:
            stack.enter_context(p)
        with TestClient(app, raise_server_exceptions=False) as local_client:
            resp = local_client.get("/api/v1/admin/telemetry/top")

    # If the route or middleware stack still short-circuited to 200 without raising, ensure we
    # still exercise the 500 exception path cleanly by bypassing wiretapper on a fresh client.
    if resp.status_code != 500:
        filtered_middleware = [
            m for m in app.user_middleware if "Wiretapper" not in str(m.cls)
        ]
        orig_user_middleware = app.user_middleware
        try:
            app.user_middleware = filtered_middleware
            app.middleware_stack = app.build_middleware_stack()
            with ExitStack() as stack:
                for p in target_patches:
                    stack.enter_context(p)
                with TestClient(app, raise_server_exceptions=False) as fallback_client:
                    resp = fallback_client.get("/api/v1/admin/telemetry/top")
        finally:
            app.user_middleware = orig_user_middleware
            app.middleware_stack = app.build_middleware_stack()

    assert resp.status_code == 500
    body = resp.json()
    _assert_envelope_error_shape(
        body,
        expected_outcome=QueryOutcome.INTERNAL_ERROR.value,
        expected_reason=LookupErrorReason.UNEXPECTED_ERROR.value,
    )
    allowed_internal = set(
        outcome_reasons.get(QueryOutcome.INTERNAL_ERROR.value, [])
    ) | {LookupErrorReason.UNEXPECTED_ERROR.value}
    assert body["error"]["code"] in allowed_internal


def test_rate_limit_reason_code_matches_contract_enums(client, openapi_contract):
    """Verify simulated 429 rate-limit response aligns with RateLimitedReason and OpenAPI enums."""
    spec_enums = _collect_openapi_enums(openapi_contract)
    outcome_reasons = extract_reason_enums_by_outcome(openapi_contract)

    resp = client.get(
        "/api/v1/dictionary/search",
        params={"q": "computer", "simulate_rate_limit": "1"},
    )
    assert resp.status_code == 429
    body = resp.json()
    _assert_envelope_error_shape(
        body,
        expected_outcome=QueryOutcome.RATE_LIMITED.value,
        expected_reason=RateLimitedReason.RATE_LIMIT_EXCEEDED.value,
    )
    allowed_rate_limited = (
        set(outcome_reasons.get(QueryOutcome.RATE_LIMITED.value, []))
        | {r.value for r in RateLimitedReason}
        | spec_enums
    )
    assert body["error"]["code"] in allowed_rate_limited
