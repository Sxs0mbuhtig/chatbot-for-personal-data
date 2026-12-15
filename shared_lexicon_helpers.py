from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from khmer_normalizer import clean_khmer_text as _canon_clean_khmer_text

logger = logging.getLogger(__name__)

KHMER_ZW_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
KHMER_PUNCT_RE = re.compile(r"[\u17d4-\u17da]+")
MULTI_SPACE_RE = re.compile(r"\s+")


def hash_user_ip(ip: str) -> str:
    return hashlib.sha256((ip or "unknown").encode("utf-8")).hexdigest()


def find_registered_dictionary_path(
    app: FastAPI,
    methods: Iterable[str] = ("POST",),
    path_keywords: Iterable[str] = ("dictionary", "lexicon", "entry"),
) -> str:
    """Resolve a registered FastAPI route path matching HTTP methods and dictionary keywords."""
    wanted_methods = {m.upper() for m in methods}
    for route in getattr(app, "routes", []):
        route_methods = {m.upper() for m in (getattr(route, "methods", None) or ())}
        route_path = getattr(route, "path", "")
        if route_methods & wanted_methods and any(
            k in route_path for k in path_keywords
        ):
            return route_path
    raise AssertionError(
        f"No registered route matching methods={sorted(wanted_methods)} and keywords={list(path_keywords)}"
    )


def clean_khmer_text(*args, **kwargs):
    return _canon_clean_khmer_text(*args, **kwargs)


def normalize_khmer_orthography_canonical(text: str | None) -> str:
    """Canonical Khmer orthography normalization for indexing and comparison."""
    return clean_khmer_text(text, strip_punctuation=False)


def sanitize_khmer_punctuation_canonical(text: str | None) -> str:
    """Sanitize Khmer punctuation marks into normalized whitespace."""
    return clean_khmer_text(text, strip_punctuation=True)


def format_lexicon_document(doc: dict[str, Any]) -> dict[str, Any]:
    """Normalize common string fields on a lexicon document dictionary."""
    formatted = dict(doc)
    for key in ("headword", "canonical_headword", "norm_root", "definition_km"):
        if isinstance(formatted.get(key), str):
            formatted[key] = clean_khmer_text(formatted[key], strip_punctuation=False)
    return formatted


def load_json_dict(path: str | Path) -> dict[str, Any]:
    """Safely load a JSON object from disk, returning an empty dict when absent or invalid."""
    target = Path(path)
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed reading JSON from %s: %s", target, exc)
        return {}


def save_json_dict(path: str | Path, payload: dict[str, Any]) -> None:
    """Persist a dictionary as UTF-8 JSON with parent directory creation."""
    target = Path(path)
    if target.parent:
        target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
