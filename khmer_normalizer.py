from __future__ import annotations

import re
from urllib.parse import unquote
import unicodedata2 as unicodedata

# Khmer Unicode Code Point Sets
KHMER_BASE_CONSONANTS = set(chr(c) for c in range(0x1780, 0x17B4))
KHMER_CONSONANT_SHIFTERS = {"\u17c9", "\u17ca"}  # ត្រីសព្ទ (U+17C9), មូសិកទន្ត (U+17CA)
KHMER_DEPENDENT_VOWELS = set(chr(c) for c in range(0x17B6, 0x17C6))
KHMER_DIACRITICS = set(chr(c) for c in range(0x17C6, 0x17D4)) - KHMER_CONSONANT_SHIFTERS
KHMER_LEK_TO = "\u17d7"  # ៗ (U+17D7)
KHMER_KHAN = "\u17d4"  # ។ (U+17D4 Khmer Sign Khan)

# Pre-compiled Khmer syllable & grapheme patterns for performance
_SYLLABLE_PATTERN = re.compile(
    r"[\u1780-\u17b3][\u17c9\u17ca]?(?:\u17d2[\u1780-\u17b3])*(?:[\u17b6-\u17c5])*(?:[\u17c6-\u17d3])*"
)
_GRAPHEME_PATTERN = re.compile(
    r"\u17d7|[\u1780-\u17b3][\u17c9\u17ca]?(?:\u17d2[\u1780-\u17b3])*(?:[\u17b6-\u17c5])*(?:[\u17c6-\u17d3])*|[^\u1780-\u17b3]"
)

# Dangerous / injection patterns to detect and strip from untrusted input strings
_SCRIPT_TAG_PATTERN = re.compile(r"(?is)<\s*script[^>]*>.*?<\s*/\s*script\s*>")
_HTML_TAG_PATTERN = re.compile(r"(?s)<[^>]+>")
_SQL_INJECTION_PATTERN = re.compile(
    r"(?i)(?:\b(?:drop\s+table|delete\s+from|insert\s+into|update\s+\w+\s+set|union\s+select)\b|--|/\*|\*/|;)"
)
_CONTROL_CHARS_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Classical <-> Modern Independent Vowel & Phonetic Mapping Dictionary
INDEPENDENT_VOWEL_MAP: dict[str, list[str]] = {
    "ឮ": ["លឺ"],
    "លឺ": ["ឮ"],
    "រឭក": ["រលឹក", "រំលឹក"],
    "រលឹក": ["រឭក"],
    "រំលឹក": ["រឭក"],
    "ឫស": ["រឹស"],
    "រឹស": ["ឫស"],
}

_CLAUSE_MARKERS = ("ដែល", "គឺ", "ជា", "មាន", "បាន", "ត្រូវបាន")


class GuardRefusedError(ValueError):
    """Raised when an input fails safety or non-empty policy checks."""

    def __init__(
        self,
        message: str = "Input blocked by policy guardrail.",
        outcome: str = "guard-refused",
        reason: str = "policy_blocked",
        status_code: int = 422,
    ) -> None:
        super().__init__(message)
        self.outcome = outcome
        self.reason = reason
        self.status_code = status_code


def _safe_unquote(text: str) -> str:
    """Safely decodes percent-encoded UTF-8 sequences without raising on stray '%'."""
    if "%" not in text:
        return text
    try:
        return unquote(text)
    except Exception:
        return text


def has_unsafe_injection(text: str) -> bool:
    """Returns True when text contains script/HTML tags, SQL injection syntax, or control bytes."""
    if not text:
        return False
    decoded = _safe_unquote(text)
    if "\x00" in decoded or _CONTROL_CHARS_PATTERN.search(decoded):
        return True
    if _SCRIPT_TAG_PATTERN.search(decoded) or _HTML_TAG_PATTERN.search(decoded):
        return True
    if _SQL_INJECTION_PATTERN.search(decoded):
        return True
    return False


def sanitize_unsafe_input(text: str) -> str:
    """
    Strips URL percent-encoding, null bytes, control characters, HTML/script tags,
    and SQL injection fragments prior to downstream display or querying.
    """
    if not text:
        return ""

    decoded = _safe_unquote(text)
    cleaned = decoded.replace("\x00", "")
    cleaned = _CONTROL_CHARS_PATTERN.sub("", cleaned)
    cleaned = _SCRIPT_TAG_PATTERN.sub("", cleaned)
    cleaned = _HTML_TAG_PATTERN.sub("", cleaned)
    cleaned = _SQL_INJECTION_PATTERN.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def validate_non_empty_query(text: str) -> str:
    """
    Rejects unsafe injection inputs or queries that become empty after sanitization,
    raising GuardRefusedError (HTTP 422) with outcome='guard-refused' and reason='policy_blocked'.
    """
    if has_unsafe_injection(text):
        raise GuardRefusedError(
            message="Query blocked due to unsafe input pattern.",
            outcome="guard-refused",
            reason="policy_blocked",
            status_code=422,
        )

    sanitized = sanitize_unsafe_input(text)
    normalized = clean_khmer_text(sanitized)
    if not normalized:
        raise GuardRefusedError(
            message="Query is empty after sanitization.",
            outcome="guard-refused",
            reason="policy_blocked",
            status_code=422,
        )
    return normalized


def clean_khmer_text(text: str) -> str:
    """
    Decodes percent-encoding if present, performs NFC Unicode normalization,
    strips invisible byte markers (U+200B ZWSP, U+00A0 NBSP, U+00AD Soft Hyphen,
    and control/null bytes), and collapses whitespace.
    """
    if not text:
        return ""

    text = _safe_unquote(text)
    text = text.replace("\x00", "")
    text = _CONTROL_CHARS_PATTERN.sub("", text)
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"[\u200b\u00a0\u00ad]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def reorder_khmer_syllable_components(syllable: str) -> str:
    """
    Reorders a single Khmer syllable cluster into strict canonical Unicode sequence:
    Base Consonant -> Consonant Shifter -> Subscripts (Coeng + Consonant) -> Dependent Vowels -> Diacritics/Signs
    """
    if not syllable:
        return ""

    base = ""
    shifter = ""
    subscripts: list[str] = []
    vowels: list[str] = []
    diacritics: list[str] = []
    extras: list[str] = []

    i = 0
    n = len(syllable)

    while i < n:
        char = syllable[i]
        if char == "\u17d2":  # Coeng (ជើង)
            if i + 1 < n:
                subscripts.append(char + syllable[i + 1])
                i += 2
                continue
            subscripts.append(char)
            i += 1
            continue
        if char in KHMER_CONSONANT_SHIFTERS:
            if not shifter:
                shifter = char
        elif char in KHMER_DEPENDENT_VOWELS:
            vowels.append(char)
        elif char in KHMER_DIACRITICS:
            diacritics.append(char)
        elif char in KHMER_BASE_CONSONANTS and not base:
            base = char
        else:
            if not base:
                base = char
            else:
                extras.append(char)
        i += 1

    return (
        base
        + shifter
        + "".join(subscripts)
        + "".join(vowels)
        + "".join(diacritics)
        + "".join(extras)
    )


def normalize_khmer_unicode(text: str) -> str:
    """
    Full canonical Khmer Unicode normalizer:
    Cleans invisible/control bytes, applies NFC, and reorders syllable components canonically.
    """
    cleaned = clean_khmer_text(text)
    if not cleaned:
        return ""

    parts: list[str] = []
    last_idx = 0
    for match in _SYLLABLE_PATTERN.finditer(cleaned):
        start, end = match.span()
        if start > last_idx:
            parts.append(cleaned[last_idx:start])
        parts.append(reorder_khmer_syllable_components(match.group(0)))
        last_idx = end

    if last_idx < len(cleaned):
        parts.append(cleaned[last_idx:])

    return "".join(parts)


def get_independent_vowel_variants(text: str) -> list[str]:
    """
    Generates classical <-> modern independent vowel bridging variants.
    (e.g., ឮ <-> លឺ, រឭក <-> រលឹក/រំលឹក, ឫស <-> រឹស).
    """
    clean = clean_khmer_text(text)
    if not clean:
        return []

    variants: set[str] = set()
    if clean in INDEPENDENT_VOWEL_MAP:
        variants.update(INDEPENDENT_VOWEL_MAP[clean])

    for src, targets in INDEPENDENT_VOWEL_MAP.items():
        if src in clean:
            for tgt in targets:
                variants.add(clean.replace(src, tgt))

    return list(variants)


def extract_echo_roots(text: str) -> list[str]:
    """
    Splits reduplicated compounds into constituent root syllables and full text.
    (e.g., ងីងើ -> ['ងី', 'ងើ', 'ងីងើ'], តេងតាងៗ -> ['តេង', 'តាង', 'តេងតាង']).
    """
    if not text:
        return []

    clean = clean_khmer_text(text)
    root_text = re.sub(rf"[\s\u17d4\u17d7]+$", "", clean).strip()
    if not root_text:
        return []

    n = len(root_text)
    if n >= 4 and n % 2 == 0:
        half = n // 2
        s1, s2 = root_text[:half], root_text[half:]
        if s1 and s2:
            return [s1, s2, root_text]

    return [root_text]


def count_khmer_graphemes(text: str) -> int:
    """
    Accurately counts Khmer visual grapheme clusters instead of raw code points.
    Counts U+17D7 (លេខទោ / ៗ) as an independent grapheme token.
    """
    if not text:
        return 0

    clean = clean_khmer_text(text)
    if not clean:
        return 0

    clusters = _GRAPHEME_PATTERN.findall(clean)
    return len([c for c in clusters if c.strip()])


def sanitize_khmer_punctuation(text: str) -> str:
    """
    Orthographic Punctuation & Spacing Sanitizer for Khmer script:
    1. Replaces every loan comma (,) not followed by whitespace with ', ' and collapses extra spaces.
    2. Collapses repeated Khmer Khan (។, U+17D4) marks to a single '។'.
    3. Strips trailing colons (:), periods (.), and whitespace on non-Khan endings.
    4. Terminates complete sentences/clauses with Khmer Khan (។, U+17D4) while keeping
       short phrases/fragments/POS labels cleanly terminated without trailing colons or periods.
    """
    if not text:
        return ""

    cleaned = clean_khmer_text(sanitize_unsafe_input(text))
    if not cleaned:
        return ""

    # 1. Normalize loan commas so ',' is followed by a single space
    cleaned = re.sub(r",\s*", ", ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # 2. Collapse consecutive Khmer Khan (។, U+17D4) marks first
    cleaned = re.sub(rf"{KHMER_KHAN}+", KHMER_KHAN, cleaned)

    # If already ending with single Khan, return cleanly
    if cleaned.endswith(KHMER_KHAN):
        return cleaned

    # 3. Strip trailing colons, periods, and whitespace
    cleaned = re.sub(r"[:.\s]+$", "", cleaned).strip()
    if not cleaned:
        return ""

    # 4. Contextual sentence termination with Khmer Khan (។, U+17D4)
    if len(cleaned) >= 15 or any(marker in cleaned for marker in _CLAUSE_MARKERS):
        return f"{cleaned}{KHMER_KHAN}"

    return cleaned


def normalize_khmer_orthography(text: str) -> str:
    """
    Canonical orthography normalizer.
    Avoids destructive character substitutions (such as globally rewriting 'ន' -> 'ណ')
    and delegates to safe canonical Unicode syllable reordering.
    """
    return normalize_khmer_unicode(text)
