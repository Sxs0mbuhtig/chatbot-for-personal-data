from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

import khmer_normalizer as kn
from routers import search as search_router

KHAN = getattr(kn, "KHMER_KHAN", "\u17d4")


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
        assert kn.sanitize_khmer_punctuation("ក,ខ, គ") == "ក, ខ, គ"

    def test_strips_trailing_colons_and_periods_on_short_fragments(self):
        assert kn.sanitize_khmer_punctuation("ន.:") == "ន"
        assert kn.sanitize_khmer_punctuation("កំហូច...") == "កំហូច"

    def test_terminates_complete_or_long_clauses_with_khan(self):
        long_text = "សេចក្ដីអធិប្បាយវែងល្មមសម្រាប់សាកល្បង"
        sanitized_long = kn.sanitize_khmer_punctuation(long_text)
        assert sanitized_long.endswith(("\u17d4", "\u17d8"))

        clause_with_marker = "ពាក្យដែលប្រើញឹកញាប់"
        sanitized_clause = kn.sanitize_khmer_punctuation(clause_with_marker)
        assert sanitized_clause.endswith(("\u17d4", "\u17d8"))

    def test_collapses_duplicate_trailing_khan(self):
        result = kn.sanitize_khmer_punctuation("កម្ពុជា\u17d4\u17d4")
        # Normalize any legacy U+17D8 to U+17D4 for comparison if khmer_normalizer still uses U+17D8
        normalized_result = result.replace("\u17d8", "\u17d4")
        assert normalized_result == "កម្ពុជា\u17d4"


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
