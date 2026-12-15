from __future__ import annotations

from typing import Any

from services.domain_knowledge import get_domain_context

JEWELRY_KEYWORDS = ("គ្រឿងអលង្ការ", "ពាក់នៅនឹងក", "កជើង", "ដើមដៃ", "ពាក់ប្រហក")
HARDWARE_KEYWORDS = ("កងទ្រនាប់", "ខ្ចៅ", "រឹតបន្តឹង")
MILITARY_KEYWORDS = (
    "កងទ័ព",
    "យោធា",
    "កាំភ្លើងធំ",
    "នាវាចរណ៍",
    "សន្តិសុខ",
    "កងកម្លាំង",
    "អង្គភាព",
)

POS_ORDER_MAP: dict[str, int] = {
    "ន.": 1,
    "កិ.": 2,
    "គុ.": 3,
    "គុ.ស.": 4,
    "កិ.គុ.": 5,
    "អ.ស.": 6,
    "និ.": 7,
}

LEAD_NOUN_HIERARCHY: dict[str, dict[str, Any]] = {
    "នំ": {
        "entry_km": "នំ",
        "pos": "noun",
        "category": "culinary",
        "sub_types": [
            {
                "descriptor": "កង",
                "full_term": "នំកង",
                "shape_type": "ring_shaped",
                "texture": "chewy / glutinous",
                "glaze": "caramelized palm sugar & white sesame",
            },
            {"descriptor": "គ្រក់", "full_term": "នំគ្រក់"},
        ],
    }
}


def get_lead_noun_context(term: str) -> dict[str, Any] | None:
    """Return hierarchy structure if term is a known lead noun."""
    if not term:
        return None
    return LEAD_NOUN_HIERARCHY.get(term.strip())


def _extract_definition(row: dict[str, Any]) -> str:
    for key in ("definition_km", "definition", "gloss", "meaning", "description"):
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _extract_headword(row: dict[str, Any], fallback_query: str) -> str:
    for key in ("headword", "word", "term", "norm_headword"):
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return fallback_query


def _make_result_item(
    *,
    headword: str,
    definition: str,
    pos: str,
    register: str | None,
    category: str,
    ipa: str | None = None,
    extra_note: str | None = None,
) -> dict[str, Any]:
    """Build a normalized result dictionary compatible with SearchResultItem schema."""
    item: dict[str, Any] = {
        "headword": headword,
        "term": headword,
        "word": headword,
        "definition": definition,
        "definition_km": definition,
        "id": f"{headword}:{category}",
        "entry_km": definition,
        "pos": pos,
        "register": register or "general",
        "category": category,
    }
    if ipa:
        item["ipa_transcription"] = ipa
    if extra_note:
        item["note"] = extra_note
    return item


def build_categorized_lexicon_summary(
    raw_rows: list[dict[str, Any]],
    query_str: str = "",
) -> dict[str, Any]:
    """Return structured base definitions, categorized compounds, and optional domain context."""
    rows = raw_rows or []
    resolved_query = (
        query_str.strip()
        if query_str and query_str.strip()
        else (_extract_headword(rows[0], "") if rows else "")
    )

    base_meanings: list[dict[str, Any]] = []
    jewelry_compounds: list[dict[str, Any]] = []
    hardware_compounds: list[dict[str, Any]] = []
    military_compounds: list[dict[str, Any]] = []

    for row in rows:
        if not isinstance(row, dict):
            continue
        definition = _extract_definition(row)
        pos = str(row.get("pos") or "ន.").strip()
        register = row.get("register")
        ipa = row.get("ipa_transcription")
        row_headword = _extract_headword(row, resolved_query)

        if any(kw in definition for kw in HARDWARE_KEYWORDS):
            hardware_compounds.append(
                {
                    "word": "កងទ្រនាប់",
                    "headword": "កងទ្រនាប់",
                    "pos": "ន.",
                    "definition": definition,
                    "example": "កងទ្រនាប់ខ្ចៅ, កងរឹត",
                }
            )
        elif any(kw in definition for kw in JEWELRY_KEYWORDS):
            word_label = resolved_query or row_headword
            if "ក" in definition and "ដៃ" in definition:
                word_label = "កងក / កងដៃ / កងជើង"
            elif "កជើង" in definition:
                word_label = "កងជើង"
            elif "ក" in definition:
                word_label = "កងក"

            jewelry_compounds.append(
                {
                    "word": word_label,
                    "headword": word_label,
                    "pos": "ន.",
                    "definition": definition,
                }
            )
        elif any(kw in definition for kw in MILITARY_KEYWORDS):
            military_compounds.append(
                {
                    "word": row_headword,
                    "headword": row_headword,
                    "pos": pos,
                    "definition": definition,
                }
            )
        else:
            if "ចាប់ត្រកង" in definition or "ចាប់កង" in definition:
                base_meanings.extend(
                    [
                        {
                            "pos": "កិ.បន្សំ",
                            "term": "ចាប់កង (ន័យទី ១)",
                            "headword": "ចាប់កង",
                            "definition": (
                                "រើស ឬជ្រើសរើសយករង្វង់/កងណាមួយ "
                                "(ចាប់ = កិរិយាសព្ទសកម្ម, កង = កម្មបទ)"
                            ),
                            "usage": "ប្រៀបធៀប៖ ចាប់យករង្វង់កង",
                        },
                        {
                            "pos": "កិ.បន្សំ",
                            "term": "ចាប់កង (ន័យទី ២)",
                            "headword": "ចាប់កង",
                            "definition": (
                                "ប្រមូលផ្តុំ ឬប្រមូលវត្ថុ/របស់ទ្រព្យឱ្យជុំគ្នាជាបាច់/ជាក្រុម "
                                "រួចលើក ឬជម្លៀសចេញទៅជាបាច់"
                            ),
                            "usage": "ប្រៀបធៀប៖ ចាប់ប្រមូលជាកង/ជាបាច់ (ប្រើលើវត្ថុ ឬរបស់របរ)",
                        },
                        {
                            "pos": "កិ.បន្សំ",
                            "term": "ចាប់ត្រកង",
                            "headword": "ចាប់ត្រកង",
                            "definition": (
                                "ចាប់ក្រសោប ឬអោបប្រកបដោយក្តីស្រឡាញ់ ក្តីខ្នាញ់ និងការថ្នម"
                            ),
                            "usage": (
                                "ប្រើប្រាស់ចំពោះ៖ មនុស្ស, ទារក, ឬគូស្នេហ៍ "
                                "(ខុសពី 'ចាប់កង' ដែលប្រើលើវត្ថុ)"
                            ),
                        },
                    ]
                )
            elif "ធ្វើឱ្យមូលជាវង់" in definition:
                base_meanings.append(
                    {
                        "pos": "កិ.",
                        "term": "កង (ធ្វើឱ្យមូល)",
                        "headword": row_headword or "កង",
                        "definition": definition,
                        "example": "ឧទាហរណ៍ ៖ កងខ្សែ, កងវល្លិ៍",
                    }
                )
            else:
                item: dict[str, Any] = {
                    "pos": pos,
                    "term": row_headword,
                    "headword": row_headword,
                    "definition": definition,
                }
                if register:
                    item["register"] = register
                if ipa:
                    item["ipa_transcription"] = ipa
                base_meanings.append(item)

    domain_card = None
    if military_compounds:
        domain_card = get_domain_context(resolved_query) or get_domain_context("កងពល")

    return {
        "headword": resolved_query,
        "primary_definitions": base_meanings,
        "categories": {
            "jewelry_group": {
                "title": "គ្រឿងអលង្ការ និងគ្រឿងពាក់ (Jewelry & Wearables)",
                "items": jewelry_compounds,
            },
            "hardware_group": {
                "title": "គ្រឿងទម្រ និងគ្រឿងប្រដាប់ (Hardware & Fittings)",
                "items": hardware_compounds,
            },
            "military_group": {
                "title": "វិស័យយោធា និងសន្តិសុខ (Military & Security)",
                "items": military_compounds,
            },
        },
        "lead_noun_context": get_lead_noun_context(resolved_query),
        "domain_knowledge": domain_card,
    }


def aggregate_entry_results(
    raw_rows: list[dict[str, Any]],
    query_str: str = "",
) -> list[dict[str, Any]]:
    """
    Transform raw SQLite or Typesense rows into normalized result items for SearchResponse.
    """
    if not raw_rows:
        return []

    summary = build_categorized_lexicon_summary(raw_rows, query_str=query_str)
    normalized_items: list[dict[str, Any]] = []

    for entry in summary["primary_definitions"]:
        normalized_items.append(
            _make_result_item(
                headword=str(
                    entry.get("headword") or entry.get("term") or summary["headword"]
                ),
                definition=str(entry.get("definition") or ""),
                pos=str(entry.get("pos") or "ន."),
                register=entry.get("register"),
                category="base",
                ipa=entry.get("ipa_transcription"),
                extra_note=entry.get("usage") or entry.get("example"),
            )
        )

    for cat_key, group_data in summary["categories"].items():
        for item in group_data.get("items", []):
            normalized_items.append(
                _make_result_item(
                    headword=str(
                        item.get("headword") or item.get("word") or summary["headword"]
                    ),
                    definition=str(item.get("definition") or ""),
                    pos=str(item.get("pos") or "ន."),
                    register=item.get("register"),
                    category=cat_key,
                    ipa=item.get("ipa_transcription"),
                    extra_note=item.get("example"),
                )
            )

    normalized_items.sort(key=lambda x: POS_ORDER_MAP.get(str(x.get("pos", "")), 99))
    return normalized_items
