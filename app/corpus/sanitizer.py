import hashlib
import logging
import re
import unicodedata

from app.corpus.idempotency import IngestionLedger

logger = logging.getLogger("km_lexicon.sanitizer")


class CorpusSanitizer:
    """Sanitizes, normalizes, and deduplicates Khmer and multi-language corpus text."""

    @staticmethod
    def normalize_text(text: str) -> str:
        """Normalize text using NFC, clean ZWSP boundaries, and normalize whitespace."""
        if not text:
            return ""

        # 1. Unicode NFC Normalization
        text = unicodedata.normalize("NFC", text)

        # 2. Control character cleanup (preserve ZWSP \u200b and ZWNJ \u200c, remove others)
        cleaned_chars = []
        for char in text:
            cat = unicodedata.category(char)
            if cat.startswith("C") and char not in ("\n", "\t", "\u200b", "\u200c"):
                continue
            cleaned_chars.append(char)
        text = "".join(cleaned_chars)

        # 3. ZWSP & Whitespace sanitization
        # Collapse multiple consecutive ZWSPs into a single ZWSP
        text = re.sub(r"\u200b+", "\u200b", text)

        # Remove stray ZWSP adjacent to regular whitespace
        text = re.sub(r"[ \t]*\u200b[ \t]*", "\u200b", text)

        # Normalize standard horizontal whitespace while preserving structure
        lines = text.splitlines()
        normalized_lines = []
        for line in lines:
            line_cleaned = re.sub(r"[ \t]+", " ", line).strip()
            normalized_lines.append(line_cleaned)

        # Join lines and cap consecutive newlines at a maximum of two
        text = "\n".join(normalized_lines)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()

        return text

    @staticmethod
    def compute_hash(text: str) -> str:
        """Compute SHA-256 hash of normalized text for content deduplication."""
        normalized = IngestionLedger.compute_hash(text)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
