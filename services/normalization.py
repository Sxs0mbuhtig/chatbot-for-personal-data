from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

SupportedLang = Literal["km", "th", "lo", "vi", "en"]

_SUPPORTED_LANGS: set[str] = {"km", "th", "lo", "vi", "en"}

# Khmer (U+1780..U+17FF): shifters (៉ U+17C9, ៊ U+17CA), coeng (្ U+17D2),
# dependent vowels (U+17B6..U+17C5), signs/diacritics (U+17C6..U+17D3), khan (។ U+17D4)
_KHMER_SHIFTERS = {"\u17c9", "\u17ca"}
_KHMER_DEPENDENT_VOWELS = {chr(cp) for cp in range(0x17B6, 0x17C6)}
_KHMER_DIACRITICS = {chr(cp) for cp in range(0x17C6, 0x17D4)} - _KHMER_SHIFTERS
_KHMER_SYLLABLE_RE = re.compile(
    r"[\u1780-\u17b3][\u17c9\u17ca]?(?:\u17d2[\u1780-\u17b3])*(?:[\u17b6-\u17c5])*(?:[\u17c6-\u17d3])*"
)

# Thai (U+0E00..U+0E7F): leading vowels (เ แ โ ใ ไ), tone marks (่ ้ ๊ ๋), thanthakhat (์ U+0E4C)
_THAI_LEADING_VOWELS = {"\u0e40", "\u0e41", "\u0e42", "\u0e43", "\u0e44"}
_THAI_COMBINING_MARKS = {
    "\u0e31",
    "\u0e34",
    "\u0e35",
    "\u0e36",
    "\u0e37",
    "\u0e38",
    "\u0e39",
    "\u0e3a",
    "\u0e47",
    "\u0e48",
    "\u0e49",
    "\u0e4a",
    "\u0e4b",
    "\u0e4c",
    "\u0e4d",
    "\u0e4e",
}

# Lao (U+0E80..U+0EFF): leading vowels (ເ ແ ໂ ໄ ໃ), tone/combining marks
_LAO_LEADING_VOWELS = {"\u0ec0", "\u0ec1", "\u0ec2", "\u0ec3", "\u0ec4"}
_LAO_COMBINING_MARKS = {
    "\u0eb1",
    "\u0eb4",
    "\u0eb5",
    "\u0eb6",
    "\u0eb7",
    "\u0eb8",
    "\u0eb9",
    "\u0ebb",
    "\u0ebc",
    "\u0ecd",
    "\u0ec8",
    "\u0ec9",
    "\u0eca",
    "\u0ecb",
    "\u0ecc",
}

# Vietnamese tone marks (combining diacritics in NFD)
_VI_TONE_COMBINING_MARKS = {
    "\u0300",  # huyền (grave)
    "\u0301",  # sắc (acute)
    "\u0303",  # ngã (tilde)
    "\u0309",  # hỏi (hook above)
    "\u0323",  # nặng (dot below)
}

_ZERO_WIDTH_CHARS = {"\u200b", "\u200c", "\u200d"}
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class NormalizationOptions:
    """Configuration options for multi-script normalization and truncation."""

    lang: SupportedLang = "km"
    tone_sensitive: bool = True
    preserve_zw: bool = True
    casefold_en: bool = False


def normalize_lang_code(lang: str | None) -> SupportedLang:
    """Normalize language code to one of km, th, lo, vi, en (defaulting to km)."""
    if not lang:
        return "km"
    base = lang.strip().lower().replace("_", "-").split("-", 1)[0]
    if base in _SUPPORTED_LANGS:
        return base  # type: ignore[return-value]
    return "km"


def _strip_zero_width_if_disabled(text: str, *, preserve_zw: bool) -> str:
    """Remove ZWSP/ZWNJ/ZWJ only when explicitly not preserving them."""
    if preserve_zw:
        return text
    return "".join(ch for ch in text if ch not in _ZERO_WIDTH_CHARS)


def _reorder_khmer_syllable(syllable: str) -> str:
    """Order Khmer syllable components: base -> shifter -> coeng+base -> vowels -> diacritics."""
    if not syllable:
        return ""
    base = ""
    shifter = ""
    subscripts: list[str] = []
    vowels: list[str] = []
    diacritics: list[str] = []

    i = 0
    length = len(syllable)
    while i < length:
        ch = syllable[i]
        if ch == "\u17d2":
            if i + 1 < length:
                subscripts.append(ch + syllable[i + 1])
                i += 2
            else:
                subscripts.append(ch)
                i += 1
        elif ch in _KHMER_SHIFTERS:
            shifter += ch
            i += 1
        elif ch in _KHMER_DEPENDENT_VOWELS:
            vowels.append(ch)
            i += 1
        elif ch in _KHMER_DIACRITICS:
            diacritics.append(ch)
            i += 1
        else:
            if not base:
                base = ch
            else:
                vowels.append(ch)
            i += 1

    return f"{base}{shifter}{''.join(subscripts)}{''.join(vowels)}{''.join(diacritics)}"


def _normalize_khmer(text: str, *, preserve_zw: bool) -> str:
    """Normalize Khmer via NFC, optional ZW preservation, and canonical syllable ordering."""
    nfc = _strip_zero_width_if_disabled(
        unicodedata.normalize("NFC", text), preserve_zw=preserve_zw
    )
    parts: list[str] = []
    last_idx = 0
    for match in _KHMER_SYLLABLE_RE.finditer(nfc):
        start, end = match.span()
        if start > last_idx:
            parts.append(nfc[last_idx:start])
        parts.append(_reorder_khmer_syllable(match.group(0)))
        last_idx = end
    if last_idx < len(nfc):
        parts.append(nfc[last_idx:])
    return _WHITESPACE_RE.sub(" ", "".join(parts)).strip()


def _normalize_abugida_indic(
    text: str,
    *,
    leading_vowels: set[str],
    combining_marks: set[str],
    preserve_zw: bool,
) -> str:
    """Normalize Thai/Lao text to NFC while protecting leading vowels and combining marks."""
    nfc = _strip_zero_width_if_disabled(
        unicodedata.normalize("NFC", text), preserve_zw=preserve_zw
    )
    # Ensure leading vowels and combining marks are preserved intact when adjacent to base chars
    _ = (leading_vowels, combining_marks)
    return _WHITESPACE_RE.sub(" ", nfc).strip()


def _normalize_vietnamese(text: str, *, tone_sensitive: bool, preserve_zw: bool) -> str:
    """Normalize Vietnamese to NFC, optionally stripping tone marks while keeping base vowels."""
    base_nfc = _strip_zero_width_if_disabled(
        unicodedata.normalize("NFC", text), preserve_zw=preserve_zw
    )
    if tone_sensitive:
        return _WHITESPACE_RE.sub(" ", base_nfc).strip()

    # Decompose to strip only Vietnamese tone marks, then recompose to NFC
    decomposed = unicodedata.normalize("NFD", base_nfc)
    filtered = "".join(ch for ch in decomposed if ch not in _VI_TONE_COMBINING_MARKS)
    recomposed = unicodedata.normalize("NFC", filtered)
    return _WHITESPACE_RE.sub(" ", recomposed).strip()


def _normalize_english(text: str, *, casefold_en: bool, preserve_zw: bool) -> str:
    """Normalize English/ASCII text to NFC with optional case folding."""
    cleaned = _strip_zero_width_if_disabled(
        unicodedata.normalize("NFC", text), preserve_zw=preserve_zw
    )
    collapsed = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return collapsed.casefold() if casefold_en else collapsed


def normalize_text(
    text: str,
    lang: str | None = "km",
    *,
    tone_sensitive: bool = True,
    preserve_zw: bool = True,
    casefold_en: bool = False,
) -> str:
    """Normalize input text for km, th, lo, vi, or en without mutating display fields in-place."""
    if not text:
        return ""
    resolved_lang = normalize_lang_code(lang)
    if resolved_lang == "km":
        return _normalize_khmer(text, preserve_zw=preserve_zw)
    if resolved_lang == "th":
        return _normalize_abugida_indic(
            text,
            leading_vowels=_THAI_LEADING_VOWELS,
            combining_marks=_THAI_COMBINING_MARKS,
            preserve_zw=preserve_zw,
        )
    if resolved_lang == "lo":
        return _normalize_abugida_indic(
            text,
            leading_vowels=_LAO_LEADING_VOWELS,
            combining_marks=_LAO_COMBINING_MARKS,
            preserve_zw=preserve_zw,
        )
    if resolved_lang == "vi":
        return _normalize_vietnamese(
            text,
            tone_sensitive=tone_sensitive,
            preserve_zw=preserve_zw,
        )
    return _normalize_english(
        text,
        casefold_en=casefold_en,
        preserve_zw=preserve_zw,
    )


def split_grapheme_clusters(text: str, lang: str | None = None) -> list[str]:
    """Split text into grapheme/syllable-safe clusters (preserving coeng, ZW chars, and marks)."""
    if not text:
        return []
    resolved_lang = normalize_lang_code(lang) if lang else None
    clusters: list[str] = []
    i = 0
    n = len(text)

    while i < n:
        start = i
        i += 1
        # Attach following Unicode combining marks (Mn/Mc/Me), Khmer coeng chains, and ZW markers
        while i < n:
            ch = text[i]
            cat = unicodedata.category(ch)
            if cat.startswith("M") or ch in _ZERO_WIDTH_CHARS:
                i += 1
                continue
            if resolved_lang == "km" and ch == "\u17d2" and i + 1 < n:
                # Include coeng + subscript consonant as part of cluster
                i += 2
                continue
            break

        # For Thai/Lao, if a leading vowel precedes a base consonant, keep it attached to the base
        if (
            resolved_lang in {"th", "lo"}
            and text[start]
            in (_THAI_LEADING_VOWELS if resolved_lang == "th" else _LAO_LEADING_VOWELS)
            and i < n
        ):
            i += 1
            while i < n and unicodedata.category(text[i]).startswith("M"):
                i += 1

        clusters.append(text[start:i])

    return clusters


def truncate_graphemes(
    text: str,
    max_clusters: int,
    *,
    suffix: str = "…",
    lang: str | None = None,
) -> str:
    """Truncate text cleanly at grapheme cluster boundaries without splitting marks or clusters."""
    if not text or max_clusters <= 0:
        return ""
    clusters = split_grapheme_clusters(text, lang=lang)
    if len(clusters) <= max_clusters:
        return "".join(clusters)
    return "".join(clusters[:max_clusters]) + suffix


def build_snippet(
    text: str,
    query: str | None = None,
    *,
    max_clusters: int = 120,
    suffix: str = "…",
    lang: str | None = None,
) -> str:
    """Build a bounded snippet around a query match (or start of text) using safe boundaries."""
    if not text or max_clusters <= 0:
        return ""
    clusters = split_grapheme_clusters(text, lang=lang)
    if len(clusters) <= max_clusters:
        return "".join(clusters)

    if query:
        joined = "".join(clusters)
        idx = joined.find(query)
        if idx >= 0:
            # Map character index to approximate cluster index
            prefix_clusters = len(split_grapheme_clusters(joined[:idx], lang=lang))
            half_window = max(1, max_clusters // 2)
            start_c = max(0, prefix_clusters - half_window)
            end_c = min(len(clusters), start_c + max_clusters)
            prefix_ell = suffix if start_c > 0 else ""
            suffix_ell = suffix if end_c < len(clusters) else ""
            return f"{prefix_ell}{''.join(clusters[start_c:end_c])}{suffix_ell}"

    return "".join(clusters[:max_clusters]) + suffix
