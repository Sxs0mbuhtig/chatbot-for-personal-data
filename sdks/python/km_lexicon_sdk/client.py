from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Self
from urllib.parse import urlencode

import httpx


def _parse_int_header(headers: Mapping[str, str], name: str) -> int | None:
    raw = headers.get(name)
    if raw is None or raw.strip() == "":
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


@dataclass(frozen=True)
class RateLimitInfo:
    tier: str | None = None
    limit: int | None = None
    remaining: int | None = None
    burst_limit: int | None = None
    burst_remaining: int | None = None
    retry_after: int | None = None

    @classmethod
    def from_headers(cls, headers: Mapping[str, str]) -> RateLimitInfo:
        norm = {k.lower(): v for k, v in headers.items()}
        tier = norm.get("x-ratelimit-tier")
        return cls(
            tier=tier.strip() if isinstance(tier, str) and tier.strip() else None,
            limit=_parse_int_header(norm, "x-ratelimit-limit"),
            remaining=_parse_int_header(norm, "x-ratelimit-remaining"),
            burst_limit=_parse_int_header(norm, "x-ratelimit-burst-limit"),
            burst_remaining=_parse_int_header(norm, "x-ratelimit-burst-remaining"),
            retry_after=_parse_int_header(norm, "retry-after"),
        )


@dataclass
class QueryEnvelope:
    outcome: str | None
    reason: str | None
    data: Any
    error: dict[str, Any] | None
    status_code: int
    rate_limit: RateLimitInfo
    raw: dict[str, Any]

    @classmethod
    def from_response(cls, response: httpx.Response) -> QueryEnvelope:
        rate_limit = RateLimitInfo.from_headers(response.headers)
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {"data": payload}
        raw_error = payload.get("error")
        error_dict = raw_error if isinstance(raw_error, dict) else None
        return cls(
            outcome=payload.get("outcome"),
            reason=payload.get("reason"),
            data=payload.get("data"),
            error=error_dict,
            status_code=response.status_code,
            rate_limit=rate_limit,
            raw=payload,
        )


class KmLexiconError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        envelope: QueryEnvelope | None = None,
        rate_limit: RateLimitInfo | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.envelope = envelope
        self.rate_limit = rate_limit or (
            envelope.rate_limit if envelope else RateLimitInfo()
        )


class KmLexiconApiError(KmLexiconError):
    pass


class KmLexiconRateLimitError(KmLexiconApiError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 429,
        envelope: QueryEnvelope | None = None,
        rate_limit: RateLimitInfo | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=status_code,
            envelope=envelope,
            rate_limit=rate_limit,
        )
        self.retry_after = self.rate_limit.retry_after


def _build_url(path: str, params: Mapping[str, Any] | None = None) -> str:
    if not params:
        return path
    filtered = {k: v for k, v in params.items() if v is not None}
    if not filtered:
        return path
    return f"{path}?{urlencode(filtered)}"


def _process_response(response: httpx.Response) -> QueryEnvelope:
    envelope = QueryEnvelope.from_response(response)
    if response.status_code == 429 or envelope.outcome == "rate-limited":
        msg = (envelope.error or {}).get(
            "message"
        ) or f"Rate limit exceeded (HTTP {response.status_code})"
        raise KmLexiconRateLimitError(
            msg,
            status_code=response.status_code,
            envelope=envelope,
            rate_limit=envelope.rate_limit,
        )
    if response.status_code >= 400 or envelope.error is not None:
        msg = (envelope.error or {}).get(
            "message"
        ) or f"API request failed (HTTP {response.status_code})"
        raise KmLexiconApiError(
            msg,
            status_code=response.status_code,
            envelope=envelope,
            rate_limit=envelope.rate_limit,
        )
    return envelope


class _BaseClientConfig:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        *,
        api_key: str | None = None,
        client_tier: str | None = None,
        timeout: float = 15.0,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        merged: dict[str, str] = {"Accept": "application/json"}
        if headers:
            merged.update(headers)
        if api_key:
            merged["X-API-Key"] = api_key
        if client_tier:
            merged["X-Client-Tier"] = client_tier
        self._default_headers = merged


class KmLexiconClient(_BaseClientConfig):
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        *,
        api_key: str | None = None,
        client_tier: str | None = None,
        timeout: float = 15.0,
        headers: Mapping[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            client_tier=client_tier,
            timeout=timeout,
            headers=headers,
        )
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
            headers=self._default_headers,
            transport=transport,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> QueryEnvelope:
        url = _build_url(path, params)
        response = self._client.request(
            method=method,
            url=url,
            json=dict(json_body) if json_body is not None else None,
            headers=dict(headers) if headers else None,
        )
        return _process_response(response)

    def search(self, q: str, **params: Any) -> QueryEnvelope:
        merged = {"q": q, **params}
        return self.request("GET", "/api/v1/dictionary/search", params=merged)

    def get_entry(self, term: str, **params: Any) -> QueryEnvelope:
        return self.request("GET", f"/api/v1/dictionary/{term}", params=params or None)

    def create_entry(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return self.request("POST", "/api/v1/dictionary", json_body=payload)

    def search_cognates(self, q: str, **params: Any) -> QueryEnvelope:
        merged = {"q": q, **params}
        return self.request("GET", "/api/cognates/search", params=merged)

    def get_etymology_lineage(
        self, target_id: int | str, **params: Any
    ) -> QueryEnvelope:
        return self.request(
            "GET", f"/api/v1/etymology/lineage/{target_id}", params=params or None
        )

    def create_etymology_root(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return self.request("POST", "/api/v1/etymology/roots", json_body=payload)

    def create_etymology_edge(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return self.request("POST", "/api/v1/etymology/edges", json_body=payload)

    def multilingual(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return self.request("POST", "/api/v1/multilingual", json_body=payload)

    def translate(self, q: str, target_lang: str, **params: Any) -> QueryEnvelope:
        merged = {"q": q, "target_lang": target_lang, **params}
        return self.request("GET", "/api/v1/translate", params=merged)


class AsyncKmLexiconClient(_BaseClientConfig):
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        *,
        api_key: str | None = None,
        client_tier: str | None = None,
        timeout: float = 15.0,
        headers: Mapping[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            client_tier=client_tier,
            timeout=timeout,
            headers=headers,
        )
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            headers=self._default_headers,
            transport=transport,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> QueryEnvelope:
        url = _build_url(path, params)
        response = await self._client.request(
            method=method,
            url=url,
            json=dict(json_body) if json_body is not None else None,
            headers=dict(headers) if headers else None,
        )
        return _process_response(response)

    async def search(self, q: str, **params: Any) -> QueryEnvelope:
        return await self.request(
            "GET", "/api/v1/dictionary/search", params={"q": q, **params}
        )

    async def get_entry(self, term: str, **params: Any) -> QueryEnvelope:
        return await self.request(
            "GET", f"/api/v1/dictionary/{term}", params=params or None
        )

    async def create_entry(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return await self.request("POST", "/api/v1/dictionary", json_body=payload)

    async def search_cognates(self, q: str, **params: Any) -> QueryEnvelope:
        return await self.request(
            "GET", "/api/cognates/search", params={"q": q, **params}
        )

    async def get_etymology_lineage(
        self, target_id: int | str, **params: Any
    ) -> QueryEnvelope:
        return await self.request(
            "GET", f"/api/v1/etymology/lineage/{target_id}", params=params or None
        )

    async def create_etymology_root(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return await self.request("POST", "/api/v1/etymology/roots", json_body=payload)

    async def create_etymology_edge(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return await self.request("POST", "/api/v1/etymology/edges", json_body=payload)

    async def multilingual(self, payload: Mapping[str, Any]) -> QueryEnvelope:
        return await self.request("POST", "/api/v1/multilingual", json_body=payload)

    async def translate(self, q: str, target_lang: str, **params: Any) -> QueryEnvelope:
        return await self.request(
            "GET",
            "/api/v1/translate",
            params={"q": q, "target_lang": target_lang, **params},
        )
