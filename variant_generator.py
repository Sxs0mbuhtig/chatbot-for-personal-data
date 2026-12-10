import re
import unicodedata

MAX_VARIANTS_PER_QUERY = 10
SHIFTER_MUUSIKATOAN = "\u17ca"  # ៊
SHIFTER_TRIISAP = "\u17c9"       # ៉

_FIXED_PHRASE_VARIANTS: dict[str, list[str]] = {
    "រឭក": ["រលឹក", "រំលឹក"],
    "រលឹក": ["រឭក", "រំលឹក"],
    "រំលឹក": ["រឭក", "រលឹក"],
    "ឮ": ["លឺ"],
    "លឺ": ["ឮ"],
}


def normalize_khmer_query(raw_q: str) -> str:
    nfc = unicodedata.normalize("NFC", raw_q or "")
    return re.sub(r"\s+", " ", nfc).strip()


def generate_tier2_variants(
    raw_q: str,
    max_variants: int = MAX_VARIANTS_PER_QUERY,
) -> list[str]:
    """Return up to `max_variants` ordered, deduplicated query variants."""
    base = normalize_khmer_query(raw_q)
    if not base:
        return []

    candidates: list[str] = [base]

    def _add(v: str) -> None:
        v_norm = normalize_khmer_query(v)
        if v_norm and v_norm not in candidates and len(candidates) < max_variants:
            candidates.append(v_norm)

    # 1. Exact/sub-token independent vowel & irregular lexical variants
    if base in _FIXED_PHRASE_VARIANTS:
        for alt in _FIXED_PHRASE_VARIANTS[base]:
            _add(alt)

    for src, alts in _FIXED_PHRASE_VARIANTS.items():
        if src in base:
            for alt in alts:
                _add(base.replace(src, alt))

    # 2. Consonant shifter permutations (៉ <-> ៊ and insertion/removal)
    if SHIFTER_TRIISAP in base:
        _add(base.replace(SHIFTER_TRIISAP, SHIFTER_MUUSIKATOAN))
        _add(base.replace(SHIFTER_TRIISAP, ""))
    if SHIFTER_MUUSIKATOAN in base:
        _add(base.replace(SHIFTER_MUUSIKATOAN, SHIFTER_TRIISAP))
        _add(base.replace(SHIFTER_MUUSIKATOAN, ""))

    # Attach shifters after Khmer consonants (U+1780..U+17A2) if absent
    for idx, ch in enumerate(base):
        if len(candidates) >= max_variants:
            break
        if "\u1780" <= ch <= "\u17a2":
            next_ch = base[idx + 1] if idx + 1 < len(base) else ""
            if next_ch not in (SHIFTER_TRIISAP, SHIFTER_MUUSIKATOAN):
                _add(base[: idx + 1] + SHIFTER_MUUSIKATOAN + base[idx + 1 :])
                _add(base[: idx + 1] + SHIFTER_TRIISAP + base[idx + 1 :])

    # 3. L / R / ឡ alternations (ល <-> រ <-> ឡ)
    for idx, ch in enumerate(base):
        if len(candidates) >= max_variants:
            break
        if ch == "ល":
            _add(base[:idx] + "រ" + base[idx + 1 :])
            _add(base[:idx] + "ឡ" + base[idx + 1 :])
        elif ch == "រ":
            _add(base[:idx] + "ល" + base[idx + 1 :])
            _add(base[:idx] + "ឡ" + base[idx + 1 :])
        elif ch == "ឡ":
            _add(base[:idx] + "ល" + base[idx + 1 :])
            _add(base[:idx] + "រ" + base[idx + 1 :])

    return candidates[:max_variants]
