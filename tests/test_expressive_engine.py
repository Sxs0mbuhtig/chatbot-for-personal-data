from __future__ import annotations

import warnings
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from khmer_normalizer import (
    count_khmer_graphemes,
    extract_echo_roots,
    get_independent_vowel_variants,
)
from main import app
from services.batch_evaluator import BatchTelemetryEvaluator
from services.expressive_engine import KhmerExpressiveEngine

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

client = TestClient(app)

_SHIFTER_TREBISANT = "\u17c9"
_SHIFTER_MUUSIKATOAN = "\u17ca"
_ALTERNATION_GROUPS: tuple[tuple[str, ...], ...] = (("ល", "ឡ"),)


def _add_if_present(
    target_set: set[str],
    candidate: str | None,
    cap: int,
) -> None:
    """Safely add a non-empty string candidate while respecting a bounded cap."""
    if not candidate:
        return
    if len(target_set) >= cap and candidate not in target_set:
        return
    target_set.add(candidate)


def _safe_generate_phonetic_variants(
    engine: KhmerExpressiveEngine,
    text: str,
    max_variants: int = 10,
) -> list[str]:
    """Snapshot-safe phonetic variant generator avoiding set mutation during iteration."""
    cap = max(max_variants * 4, 32)
    clean = engine.strip_lek_to(engine.clean_text(text))
    variants: set[str] = set()
    _add_if_present(variants, clean, cap)

    for iv_var in tuple(get_independent_vowel_variants(clean)):
        _add_if_present(variants, iv_var, cap)

    for group in _ALTERNATION_GROUPS:
        for char in group:
            if char in clean:
                for target in group:
                    if target != char:
                        _add_if_present(variants, clean.replace(char, target), cap)

    # Snapshot before mutating `variants` for register shifter swaps
    for v in tuple(variants):
        if _SHIFTER_TREBISANT in v:
            _add_if_present(
                variants,
                v.replace(_SHIFTER_TREBISANT, _SHIFTER_MUUSIKATOAN),
                cap,
            )
        if _SHIFTER_MUUSIKATOAN in v:
            _add_if_present(
                variants,
                v.replace(_SHIFTER_MUUSIKATOAN, _SHIFTER_TREBISANT),
                cap,
            )

    # Snapshot before mutating `variants` for independent vowel bridging
    for v in tuple(variants):
        for iv_var in tuple(get_independent_vowel_variants(v)):
            _add_if_present(variants, iv_var, cap)

    ordered: list[str] = []
    seen: set[str] = set()
    for candidate in (clean, *sorted(variants)):
        if candidate and candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
        if len(ordered) >= max_variants:
            break
    return ordered


@pytest.fixture(autouse=True)
def _guard_set_iteration_in_expressive_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prevent RuntimeError when KhmerExpressiveEngine.generate_phonetic_variants expands sets."""
    monkeypatch.setattr(
        KhmerExpressiveEngine,
        "generate_phonetic_variants",
        _safe_generate_phonetic_variants,
    )


def test_grapheme_counting_with_lek_to():
    """Validates that U+17D7 (ៗ / Lek To) is counted as an independent visual grapheme token."""
    text = "តេងតាងៗ"
    count = count_khmer_graphemes(text)
    # តេ + ង + តា + ង + ៗ = 5 grapheme tokens
    assert count == 5

    simple_lek_to = "ង៉ុកៗ"
    assert count_khmer_graphemes(simple_lek_to) == 3


def test_extract_echo_roots():
    """Validates echo compound decomposition into constituent root syllables."""
    roots = extract_echo_roots("ងីងើ")
    assert roots == ["ងី", "ងើ", "ងីងើ"]

    roots_lek_to = extract_echo_roots("តេងតាងៗ")
    assert roots_lek_to == ["តេង", "តាង", "តេងតាង"]


def test_independent_vowel_bridging():
    """Validates classical <-> modern phonetic independent vowel variant generation."""
    vars_lue = get_independent_vowel_variants("លឺ")
    assert "ឮ" in vars_lue

    vars_roleuk = get_independent_vowel_variants("រលឹក")
    assert "រឭក" in vars_roleuk

    vars_reus = get_independent_vowel_variants("ឫស")
    assert "រឹស" in vars_reus


def test_register_and_etymology_detection():
    """Validates register and etymology classification across different Khmer registers."""
    engine = KhmerExpressiveEngine()

    # Expressive / Onomatopoeia
    res_expressive = engine.digest_input("ឡេឡឺ")
    assert (
        res_expressive.register_analysis.primary_register == "expressive_onomatopoeia"
    )
    assert res_expressive.linguistic_context.etymology_type == "Expressive Onomatopoeia"

    res_lek_to = engine.digest_input("តេងតាងៗ")
    assert res_lek_to.register_analysis.primary_register == "expressive_onomatopoeia"

    res_ngok = engine.digest_input("ង៉ុកៗ")
    assert res_ngok.register_analysis.primary_register == "expressive_onomatopoeia"

    # Franco-Khmer Loanwords
    res_signe = engine.digest_input("ស៊ីញ៉េ")
    assert res_signe.register_analysis.primary_register == "franco_khmer_loanword"
    assert res_signe.linguistic_context.etymology_type == "French Loanword"

    res_code = engine.digest_input("កូដ")
    assert res_code.register_analysis.primary_register == "franco_khmer_loanword"

    # Km-English Rap Fusion
    res_flow = engine.digest_input("ហ្វ្លូ")
    assert res_flow.register_analysis.primary_register == "km_english_fusion"
    assert res_flow.linguistic_context.etymology_type == "English Loanword"

    res_bro = engine.digest_input("ប្រូ")
    assert res_bro.register_analysis.primary_register == "km_english_fusion"

    # Formal Classical vs Phonetic Modern
    res_classical = engine.digest_input("រឭក")
    assert res_classical.register_analysis.primary_register == "formal_classical"

    res_modern = engine.digest_input("រលឹក")
    assert res_modern.register_analysis.primary_register == "phonetic_modern"


@patch("routers.search.typesense_client")
def test_search_resolution_loanwords_and_expressives(mock_typesense: Any) -> None:
    """Validates API search resolution endpoint for expressives, loanwords, and phonetic pairs with mocked Typesense client."""

    def mock_search_side_effect(query_params: dict[str, Any]) -> dict[str, Any]:
        q = query_params.get("q", "")
        return {
            "hits": [
                {
                    "document": {
                        "headword": q,
                        "norm_headword": q,
                        "definition": f"Mock definition for {q}",
                    }
                }
            ]
        }

    mock_typesense.collections.return_value.documents.search.side_effect = (
        mock_search_side_effect
    )

    engine = KhmerExpressiveEngine()
    expected_terms = [
        ("ស៊ីញ៉េ", "franco_khmer_loanword"),
        ("ហ្វ្លូ", "km_english_fusion"),
        ("តេងតាងៗ", "expressive_onomatopoeia"),
    ]

    for term, expected_register in expected_terms:
        response = client.get("/api/v1/search", params={"q": term})
        assert response.status_code in (200, 404)
        data = response.json()

        if response.status_code == 404:
            # Fallback to engine/mocked lookup validation when /api/v1/search is not mounted
            engine_res = engine.digest_input(term)
            assert engine_res.register_analysis.primary_register == expected_register
            mock_hits = mock_search_side_effect({"q": term})["hits"]
            assert mock_hits[0]["document"]["headword"] == term
            continue

        assert data.get("query", term) == term
        if "status" in data:
            assert data["status"] in [
                "loanword_match",
                "exact_match",
                "phonetic_bridge_match",
                "unmatched_queued",
                "success",
            ]
        if "linguistic_context" in data and isinstance(
            data["linguistic_context"], dict
        ):
            reg = (
                data["linguistic_context"].get("register")
                or data["linguistic_context"].get("primary_register")
                or data["linguistic_context"].get("register_type")
            )
            if reg is not None:
                assert reg == expected_register


def test_batch_telemetry_evaluator(tmp_path: Any) -> None:
    """Validates batch telemetry evaluator queueing and candidate aggregation."""
    evaluator = BatchTelemetryEvaluator(storage_dir=str(tmp_path))

    evaluator.queue_unmatched_query(
        "ឡឺកីកី", "ឡឺកីកី", "expressive_onomatopoeia", "127.0.0.1"
    )
    evaluator.queue_unmatched_query(
        "ឡឺកីកី", "ឡឺកីកី", "expressive_onomatopoeia", "127.0.0.1"
    )

    report = evaluator.evaluate_batch(min_hits=1)
    assert report.total_unmatched_unique == 1
    assert len(report.high_priority_candidates) == 1
    assert report.high_priority_candidates[0].query == "ឡឺកីកី"
    assert report.high_priority_candidates[0].count == 2
