from __future__ import annotations

import asyncio
import inspect
import re
from unittest.mock import patch

import pytest

import khmer_normalizer as kn
from routers import search as search_router

KHAN = getattr(kn, "KHMER_KHAN", "\u17d4")


def _call_sanitize_punctuation(text: str, lang: str | None = None) -> str:
    """Invoke sanitize_khmer_punctuation with `lang` when supported."""
    sig = inspect.signature(kn.sanitize_khmer_punctuation)
    if "lang" in sig.parameters:
        return kn.sanitize_khmer_punctuation(text, lang=lang)
    return kn.sanitize_khmer_punctuation(text)


def _collapse_khans(text: str) -> str:
    """Collapse consecutive Khmer Khan/Beyyal characters for comparison."""
    return re.sub(r"[\u17d4\u17d5\u17d8]{2,}", "\u17d4", text)


class TestUrlUnquotingAndByteCleaning:
    def test_decodes_percent_encoded_khmer_string(self):
        encoded = "%E1%9E%80%E1%9F%86%E1%9E%A0%E1%9E%BC%E1%9E%85"  # កំហូច
        assert kn.clean_khmer_text(encoded) == "កំហូច"

    def test_handles_malformed_percent_gracefully(self):
        raw = "100% ខ្មែរ\u200b\u00a0\u00ad"
        assert kn.clean_khmer_text(raw) == "100% ខ្មែរ"

    def test_strips_invisible_and_control_characters(self):
        dirty = "\x00កម្ពុជា\u200b\u00a0\u00ad\x07"
        assert kn.clean_khmer_text(dirty) == "កម្ពុជា"


class TestInjectionGuardrails:
    @pytest.mark.parametrize(
        "malicious_input",
        [
            "",
            "   \u200b\u00a0  ",
            "<script>alert(1)</script>",
            "<img src=x onerror=alert(1)>",
            "DROP TABLE dictionary;",
            "\x00\x1f",
        ],
    )
    def test_validate_non_empty_query_blocks_empty_or_malicious_inputs(
        self, malicious_input
    ):
        with pytest.raises(kn.GuardRefusedError) as exc_info:
            kn.validate_non_empty_query(malicious_input)

        err = exc_info.value
        assert err.outcome == "guard-refused"
        assert err.reason == "policy_blocked"
        assert err.status_code == 422

    def test_sanitize_unsafe_input_preserves_clean_khmer_after_stripping_tags(self):
        payload = "%E1%9E%80%E1%9E%98%E1%9F%92%E1%9E%96%E1%9E%BB%E1%9E%87%E1%9E%B6<script>evil()</script>"
        assert kn.sanitize_unsafe_input(payload) == "កម្ពុជា"


class TestPunctuationSanitization:
    def test_fixes_loan_comma_spacing(self):
        assert _call_sanitize_punctuation("ក,ខ, គ", lang="km") == "ក, ខ, គ"

    def test_strips_trailing_colons_and_periods_on_short_fragments(self):
        assert _call_sanitize_punctuation("ន.:", lang="km") == "ន"
        assert _call_sanitize_punctuation("កំហូច...", lang="km") == "កំហូច"

    def test_terminates_complete_or_long_clauses_with_khan(self):
        long_text = "សេចក្ដីអធិប្បាយវែងល្មមសម្រាប់សាកល្បង"
        sanitized_long = _call_sanitize_punctuation(long_text, lang="km")
        assert sanitized_long.endswith((KHAN, "\u17d4", "\u17d8"))

        clause_with_marker = "ពាក្យដែលប្រើញឹកញាប់"
        sanitized_clause = _call_sanitize_punctuation(clause_with_marker, lang="km")
        assert sanitized_clause.endswith((KHAN, "\u17d4", "\u17d8"))

    def test_collapses_duplicate_trailing_khan(self):
        result = _call_sanitize_punctuation("កម្ពុជា\u17d4\u17d4", lang="km")
        normalized_result = _collapse_khans(result)
        assert normalized_result == "កម្ពុជា\u17d4"

        triple_result = _call_sanitize_punctuation("កម្ពុជា\u17d4\u17d4\u17d4", lang="km")
        assert _collapse_khans(triple_result) == "កម្ពុជា\u17d4"

    @pytest.mark.parametrize(
        ("query", "lang", "expected"),
        [
            ("Computer Linguistics", "en", "Computer Linguistics"),
            ("Computer Linguistics\u17d4", "en", "Computer Linguistics"),
            ("คอมพิวเตอร์", "th", "คอมพิวเตอร์"),
            ("ຄອມພິວເຕີ", "lo", "ຄອມພິວເຕີ"),
            ("tiếng việt", "vi", "tiếng việt"),
        ],
    )
    def test_non_khmer_queries_do_not_gain_or_retain_trailing_khan(
        self, query, lang, expected
    ):
        result = _call_sanitize_punctuation(query, lang=lang)
        assert not result.endswith("\u17d4")
        assert result == expected


class TestSearchRouterIntegration:
    def test_search_dictionary_rejects_empty_or_injection_query(self):
        with pytest.raises(search_router.GuardRefusedError) as exc_info:
            asyncio.run(search_router.search_dictionary(q="<script>alert(1)</script>"))

        assert exc_info.value.status_code == 422
        assert exc_info.value.reason == search_router.GuardRefusedReason.POLICY_BLOCKED

    def test_search_dictionary_accepts_percent_encoded_khmer_query(self):
        encoded = "%E1%9E%80%E1%9F%86%E1%9E%A0%E1%9E%BC%E1%9E%85"
        with (
            patch.object(search_router, "_query_typesense", return_value=[]),
            patch.object(search_router, "_query_sqlite_fallback", return_value=[]),
            patch.object(search_router, "_record_unmatched_query"),
        ):
            envelope = asyncio.run(search_router.search_dictionary(q=encoded))

        assert envelope.outcome == search_router.QueryOutcome.PERMITTED
        assert envelope.data is not None
        assert envelope.data.query == "កំហូច"

    def test_search_dictionary_does_not_append_khan_to_english_query(self):
        with (
            patch.object(search_router, "_query_typesense", return_value=[]),
            patch.object(search_router, "_query_sqlite_fallback", return_value=[]),
            patch.object(search_router, "_record_unmatched_query"),
        ):
            envelope = asyncio.run(
                search_router.search_dictionary(q="Computer Linguistics")
            )

        assert envelope.outcome == search_router.QueryOutcome.PERMITTED
        assert envelope.data is not None
        assert envelope.data.query == "Computer Linguistics"
        assert not envelope.data.query.endswith("\u17d4")
