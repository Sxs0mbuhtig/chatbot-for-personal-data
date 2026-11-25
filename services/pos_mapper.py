# services/pos_mapper.py
from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional

POS_ABBREVIATION_MAP: dict[str, str] = {
    # ថ្នាក់ពាក្យខ្មែរផ្លូវការ (Chuon Nath)
    "នាម": "ន.",
    "កិរិយា": "កិ.",
    "គុណនាម": "គុ.",
    "គុណសព្ទ": "គុ.",
    "កិរិយាវិសេសនៈ": "កិ.វិ.",
    "ធុរៈ": "ធុ.",
    "សព្វនាម": "សព្វ.",
    "ធ្យាន": "ធ្យា.",
    "អព្ពយសព្ទ": "អ.",
    "បុព្វបទ": "បុព្វ.",
    "នាមរនាប់": "ន.រនាប់",
    # English Equivalents
    "noun": "n.",
    "verb": "v.",
    "transitive_verb": "tv.",
    "intransitive_verb": "iv.",
    "adjective": "adj.",
    "adverb": "adv.",
    "preposition": "prep.",
    "classifier": "clf.",
}

BOUND_DESCRIPTORS_REGISTRY: dict[str, dict[str, Any]] = {
    "កង": {
        "entry_km": "កង",
        "pos": "modifier",
        "pos_full": "គុណនាម / ពាក្យកំណត់លក្ខណៈ",
        "usage_type": "bound_descriptor",
        "requires_lead_noun": ("នំ",),
        "canonical_form": "នំកង",
        "definition_km": "ដែល មាន រាង ជា រង្វង់ ឬ ជា កង (ប្រើ ចំពោះ នំ ៖ នំកង)។",
        "cultural_note": "នំកង ៖ នំ ប្រពៃណី ខ្មែរ ធ្វើ ពី ម្សៅ ដំណើប...",
    }
}

_CANONICAL_FORM_INDEX: dict[str, dict[str, Any]] = {
    entry["canonical_form"]: entry
    for entry in BOUND_DESCRIPTORS_REGISTRY.values()
    if isinstance(entry.get("canonical_form"), str)
}


@lru_cache(maxsize=2048)
def resolve_dependent_entry(term: str) -> Optional[Dict[str, Any]]:
    """Resolve a bound descriptor or canonical compound form to a copy of its registry entry."""
    if not term:
        return None
    cleaned = term.strip()
    if not cleaned:
        return None

    direct = BOUND_DESCRIPTORS_REGISTRY.get(cleaned)
    if direct is not None:
        return dict(direct)

    canonical = _CANONICAL_FORM_INDEX.get(cleaned)
    if canonical is not None:
        return dict(canonical)

    return None


@lru_cache(maxsize=4096)
def resolve_pos_label(raw_pos: str) -> str:
    """Map a Khmer or English part-of-speech label to its standard abbreviation."""
    if not raw_pos:
        return "ន."
    stripped = raw_pos.strip()
    if not stripped:
        return "ន."

    direct = POS_ABBREVIATION_MAP.get(stripped)
    if direct is not None:
        return direct

    return POS_ABBREVIATION_MAP.get(stripped.lower(), raw_pos)
