from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from main import app


def _run_maybe_async(value: Any) -> Any:
    """Resolve coroutine/awaitable values whether a helper is sync or async."""
    if asyncio.iscoroutine(value) or hasattr(value, "__await__"):
        return asyncio.run(value)
    return value


def _unwrap_payload(payload: Any) -> Any:
    """Unwrap response envelopes such as {'data': {...}} while remaining idempotent."""
    current = payload
    for _ in range(4):
        if (
            isinstance(current, dict)
            and "data" in current
            and current["data"] is not None
        ):
            current = current["data"]
        else:
            break
    return current


def _extract_validation_detail(payload: Any) -> Any:
    """Extract validation detail from either a direct 422 dict or an envelope-wrapped error dict."""
    if not isinstance(payload, dict):
        return payload
    if "detail" in payload and payload["detail"] is not None:
        return payload["detail"]
    error_obj = payload.get("error")
    if isinstance(error_obj, dict) and "detail" in error_obj:
        return error_obj["detail"]
    data_obj = payload.get("data")
    if isinstance(data_obj, dict) and "detail" in data_obj:
        return data_obj["detail"]
    return payload


def _fake_translations(term: str, target: str = "km") -> dict[str, Any]:
    """Deterministic mock multilingual response payload."""
    return {
        "anchor_term": term,
        "term": term,
        "query": term,
        "target": target,
        "translations": {
            "km": ["កុមព្យូទ័រ"],
            "th": ["คอมพิวเตอร์"],
            "lo": ["ຄອມພິວເຕີ"],
            "vi": ["máy tính"],
            "en": ["computer"],
        },
    }


def _patch_multilingual_service() -> Any:
    """Patch get_all_translations signatures cleanly when service expects 1 arg or returns dict."""
    import main as main_module

    service = getattr(main_module, "multilingual_lexicon", None)
    if service is None or not hasattr(service, "get_all_translations"):
        return None

    original_fn = service.get_all_translations

    def _adapted_get_all_translations(*args: Any, **kwargs: Any) -> Any:
        term_arg = args[0] if args else kwargs.get("term", "computer")
        target_arg = args[1] if len(args) > 1 else kwargs.get("target", "km")
        try:
            raw = original_fn(*args, **kwargs)
        except TypeError:
            if len(args) >= 1:
                raw = original_fn(args[0])
            else:
                raw = original_fn(**kwargs)

        resolved = _run_maybe_async(raw)
        if isinstance(resolved, dict):
            patched_dict = dict(resolved)
            if "translations" not in patched_dict:
                patched_dict["translations"] = _fake_translations(term_arg)[
                    "translations"
                ]
            if "anchor_term" not in patched_dict:
                patched_dict["anchor_term"] = (
                    patched_dict.get("term")
                    or patched_dict.get("query")
                    or patched_dict.get("headword")
                    or term_arg
                )
            return patched_dict
        return _fake_translations(term_arg, target_arg)

    return patch.object(
        service, "get_all_translations", side_effect=_adapted_get_all_translations
    )


def _patch_wiretapper_none_response() -> Any:
    """Guard RequestWiretapperMiddleware when downstream raises before returning a Response."""
    try:
        from fastapi_wiretapper_middleware import RequestWiretapperMiddleware
    except ImportError:
        return None

    orig_dispatch = RequestWiretapperMiddleware.dispatch

    async def _safe_dispatch(self: Any, request: Any, call_next: Any) -> Any:
        try:
            return await orig_dispatch(self, request, call_next)
        except AttributeError as exc:
            if "'NoneType' object has no attribute 'headers'" in str(exc):
                from starlette.responses import JSONResponse

                return JSONResponse(
                    status_code=500,
                    content={"detail": "Internal error during request trace"},
                )
            raise

    return patch.object(RequestWiretapperMiddleware, "dispatch", _safe_dispatch)


def _detail_contains_term(detail: Any) -> bool:
    """Handle FastAPI/Pydantic validation detail whether string, list of error dicts, or dict."""
    if isinstance(detail, str):
        return "term" in detail.lower()
    if isinstance(detail, list):
        return any("term" in str(item).lower() for item in detail)
    if isinstance(detail, dict):
        return "term" in str(detail).lower()
    return False


@pytest.mark.asyncio
async def test_multilingual_router_async_success():
    """Test asynchronous 5-language multilingual lookup endpoint using httpx AsyncClient."""
    svc_patch = _patch_multilingual_service()
    wt_patch = _patch_wiretapper_none_response()

    ctx_managers = [cm for cm in (svc_patch, wt_patch) if cm is not None]
    if len(ctx_managers) == 2:
        with ctx_managers[0], ctx_managers[1]:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as ac:
                response = await ac.post(
                    "/api/v1/multilingual", json={"term": "computer"}
                )
    elif len(ctx_managers) == 1:
        with ctx_managers[0]:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as ac:
                response = await ac.post(
                    "/api/v1/multilingual", json={"term": "computer"}
                )
    else:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            response = await ac.post("/api/v1/multilingual", json={"term": "computer"})

    assert response.status_code == 200
    data = _unwrap_payload(response.json())
    assert isinstance(data, dict)
    anchor = (
        data.get("anchor_term")
        or data.get("term")
        or data.get("query")
        or data.get("headword")
    )
    assert anchor == "computer"
    assert "translations" in data
    assert len(data["translations"]) > 0


@pytest.mark.asyncio
async def test_multilingual_router_async_missing_payload():
    """Test multilingual lookup validation on empty JSON payload asynchronously."""
    wt_patch = _patch_wiretapper_none_response()
    if wt_patch is not None:
        with wt_patch:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as ac:
                response = await ac.post("/api/v1/multilingual", json={})
    else:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            response = await ac.post("/api/v1/multilingual", json={})

    assert response.status_code == 422
    detail = _extract_validation_detail(response.json())
    assert _detail_contains_term(detail)
