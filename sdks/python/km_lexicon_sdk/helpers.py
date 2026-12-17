from __future__ import annotations

import unicodedata
from typing import Any

_ZERO_WIDTH = {"\u200b", "\u200c", "\u200d"}
_VI_TONE_MARKS = {"\u0300", "\u0301", "\u0303", "\u0309", "\u0323"}


def _load_backend_normalizer():
    try:
        from services.normalization import (  # type: ignore[import-not-found]
            normalize_text,
            split_grapheme_clusters,
            truncate_graphemes,
        )

        return normalize_text, split_grapheme_clusters, truncate_graphemes
    except ImportError:
        return None, None, None


def normalize_query(
    text: str,
    lang: str = "km",
    *,
    tone_sensitive: bool = True,
    preserve_zw: bool = True,
) -> str:
    """Normalize a search query for km, th, lo, vi, or en without mutating display text."""
    if not text:
        return ""
    normalize_text, _, _ = _load_backend_normalizer()
    if callable(normalize_text):
        return normalize_text(
            text,
            lang=lang,
            tone_sensitive=tone_sensitive,
            preserve_zw=preserve_zw,
        )

    cleaned = unicodedata.normalize("NFC", text)
    if not preserve_zw:
        cleaned = "".join(ch for ch in cleaned if ch not in _ZERO_WIDTH)
    if (lang or "").lower().startswith("vi") and not tone_sensitive:
        decomposed = unicodedata.normalize("NFD", cleaned)
        cleaned = unicodedata.normalize(
            "NFC", "".join(ch for ch in decomposed if ch not in _VI_TONE_MARKS)
        )
    return cleaned.strip()


def safe_truncate(
    text: str,
    max_chars: int,
    *,
    ellipsis: str = "…",
    lang: str | None = None,
) -> str:
    """Truncate text at grapheme-cluster / combining-mark boundaries rather than raw code points."""
    if not text or max_chars <= 0:
        return ""
    _, _, truncate_graphemes = _load_backend_normalizer()
    if callable(truncate_graphemes):
        return truncate_graphemes(text, max_chars, suffix=ellipsis, lang=lang)

    clusters: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        start = i
        i += 1
        while i < n and (
            unicodedata.category(text[i]).startswith("M") or text[i] in _ZERO_WIDTH
        ):
            i += 1
        clusters.append(text[start:i])

    if len(clusters) <= max_chars:
        return "".join(clusters)
    return "".join(clusters[:max_chars]) + ellipsis


def build_pin_headers(
    corpus_version: str | None = None,
    snapshot_id: str | None = None,
) -> dict[str, str]:
    """Build optional corpus/snapshot pinning headers for search & lookup requests."""
    headers: dict[str, str] = {}
    if corpus_version:
        headers["X-Corpus-Version"] = corpus_version
    if snapshot_id:
        headers["X-Snapshot-Id"] = snapshot_id
    return headers


def merge_query_params(
    base_params: dict[str, Any] | None = None,
    *,
    lang: str | None = None,
    tone_sensitive: bool | None = None,
    corpus_version: str | None = None,
    snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Attach optional language, tone-sensitivity, and corpus pin parameters cleanly."""
    params = dict(base_params or {})
    if lang is not None:
        params["lang"] = lang
    if tone_sensitive is not None:
        params["tone_sensitive"] = tone_sensitive
    if corpus_version is not None:
        params["corpus_version"] = corpus_version
    if snapshot_id is not None:
        params["snapshot_id"] = snapshot_id
    return params
