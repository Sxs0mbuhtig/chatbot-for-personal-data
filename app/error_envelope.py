from __future__ import annotations

from enum import Enum
from typing import Any, Generic, TypeVar

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

T = TypeVar("T")


class QueryOutcome(str, Enum):
    PERMITTED = "permitted"
    GUARD_REFUSED = "guard-refused"
    RATE_LIMITED = "rate-limited"
    NOT_FOUND = "not-found"
    VALIDATION_ERROR = "validation-error"
    INTERNAL_ERROR = "internal-error"


class GuardRefusedReason(str, Enum):
    DISALLOWED_REGISTER = "disallowed_register"
    POLICY_BLOCKED = "policy_blocked"
    FORBIDDEN_OPERATION = "forbidden_operation"


class RateLimitedReason(str, Enum):
    RATE_LIMIT_EXCEEDED = "rate_limit_exceeded"
    QUEUE_SATURATED = "queue_saturated"


class LookupErrorReason(str, Enum):
    TERM_NOT_FOUND = "term_not_found"
    REGISTER_NOT_FOUND = "register_not_found"
    BLANK_INPUT = "blank_input"
    SCHEMA_VALIDATION_FAILED = "schema_validation_failed"
    UNEXPECTED_ERROR = "unexpected_error"


class ErrorPayload(BaseModel):
    code: str = Field(..., description="Deterministic reason code string")
    message: str = Field(..., description="Human-readable error summary")
    detail: Any | None = Field(default=None, description="Optional structured context")


class QueryResponseEnvelope(BaseModel, Generic[T]):
    outcome: QueryOutcome = Field(..., description="Deterministic request outcome")
    reason: str | None = Field(
        default=None,
        description="Reason code when outcome is non-permitted or diagnostic",
    )
    data: T | None = Field(
        default=None,
        description="Response payload when outcome is permitted",
    )
    error: ErrorPayload | None = Field(
        default=None,
        description="Structured error details when outcome is non-permitted",
    )


class LexiconDomainError(Exception):
    """Base domain error mapped to a standardized QueryResponseEnvelope."""

    def __init__(
        self,
        *,
        outcome: QueryOutcome,
        reason: str,
        message: str,
        status_code: int,
        detail: Any = None,
    ) -> None:
        super().__init__(message)
        self.outcome = outcome
        self.reason = reason
        self.message = message
        self.status_code = status_code
        self.detail = detail


class GuardRefusedError(LexiconDomainError):
    def __init__(
        self,
        message: str = "Request refused by policy guard",
        reason: GuardRefusedReason = GuardRefusedReason.POLICY_BLOCKED,
        status_code: int = 403,
        detail: Any = None,
    ) -> None:
        super().__init__(
            outcome=QueryOutcome.GUARD_REFUSED,
            reason=reason.value,
            message=message,
            status_code=status_code,
            detail=detail,
        )


class RateLimitExceededError(LexiconDomainError):
    def __init__(
        self,
        message: str = "Rate limit exceeded",
        reason: RateLimitedReason = RateLimitedReason.RATE_LIMIT_EXCEEDED,
        status_code: int = 429,
        detail: Any = None,
    ) -> None:
        super().__init__(
            outcome=QueryOutcome.RATE_LIMITED,
            reason=reason.value,
            message=message,
            status_code=status_code,
            detail=detail,
        )


class LexiconNotFoundError(LexiconDomainError):
    def __init__(
        self,
        message: str = "Requested lexicon resource not found",
        reason: LookupErrorReason = LookupErrorReason.TERM_NOT_FOUND,
        status_code: int = 404,
        detail: Any = None,
    ) -> None:
        super().__init__(
            outcome=QueryOutcome.NOT_FOUND,
            reason=reason.value,
            message=message,
            status_code=status_code,
            detail=detail,
        )


def build_error_envelope(
    *,
    outcome: QueryOutcome,
    reason: str,
    message: str,
    status_code: int,
    detail: Any = None,
) -> JSONResponse:
    envelope = QueryResponseEnvelope[None](
        outcome=outcome,
        reason=reason,
        data=None,
        error=ErrorPayload(code=reason, message=message, detail=detail),
    )
    return JSONResponse(
        status_code=status_code, content=envelope.model_dump(mode="json")
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach standardized envelope exception handlers to FastAPI app."""

    @app.exception_handler(LexiconDomainError)
    async def handle_lexicon_domain_error(
        request: Request, exc: LexiconDomainError
    ) -> JSONResponse:
        return build_error_envelope(
            outcome=exc.outcome,
            reason=exc.reason,
            message=exc.message,
            status_code=exc.status_code,
            detail=exc.detail,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return build_error_envelope(
            outcome=QueryOutcome.VALIDATION_ERROR,
            reason=LookupErrorReason.SCHEMA_VALIDATION_FAILED.value,
            message="Request validation failed",
            status_code=422,
            detail=[
                {
                    **err,
                    "ctx": {
                        k: (str(v) if isinstance(v, BaseException) else v)
                        for k, v in (err.get("ctx") or {}).items()
                    },
                }
                if isinstance(err.get("ctx"), dict)
                else err
                for err in exc.errors()
            ],
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        request: Request, exc: HTTPException
    ) -> JSONResponse:
        if exc.status_code == 404:
            outcome = QueryOutcome.NOT_FOUND
            reason = LookupErrorReason.TERM_NOT_FOUND.value
        elif exc.status_code == 429:
            outcome = QueryOutcome.RATE_LIMITED
            reason = RateLimitedReason.RATE_LIMIT_EXCEEDED.value
        elif exc.status_code in (401, 403):
            outcome = QueryOutcome.GUARD_REFUSED
            reason = GuardRefusedReason.FORBIDDEN_OPERATION.value
        elif exc.status_code == 422:
            outcome = QueryOutcome.VALIDATION_ERROR
            reason = LookupErrorReason.BLANK_INPUT.value
        else:
            outcome = QueryOutcome.INTERNAL_ERROR
            reason = LookupErrorReason.UNEXPECTED_ERROR.value

        message = (
            exc.detail if isinstance(exc.detail, str) else f"HTTP {exc.status_code}"
        )
        detail = None if isinstance(exc.detail, str) else exc.detail
        return build_error_envelope(
            outcome=outcome,
            reason=reason,
            message=message,
            status_code=exc.status_code,
            detail=detail,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(
        request: Request, exc: Exception
    ) -> JSONResponse:
        return build_error_envelope(
            outcome=QueryOutcome.INTERNAL_ERROR,
            reason=LookupErrorReason.UNEXPECTED_ERROR.value,
            message="Internal server error",
            status_code=500,
            detail=str(exc) if app.debug else None,
        )
