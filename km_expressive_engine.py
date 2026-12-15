import json
from typing import Any

from services.expressive_engine import (
    build_typesense_payload as _svc_build_typesense_payload,
)
from services.expressive_engine import (
    clean_text as _svc_clean_text,
)
from services.expressive_engine import (
    detect_register_and_etymology as _svc_detect_register_and_etymology,
)
from services.expressive_engine import (
    digest_input as _svc_digest_input,
)
from services.expressive_engine import (
    generate_phonetic_variants as _svc_generate_phonetic_variants,
)
from services.expressive_engine import (
    strip_lek_to as _svc_strip_lek_to,
)

# =====================================================================
# CONSTANTS & PHONETIC MAPPING DICTIONARIES
# =====================================================================

KHMER_LEK_TO = "\u17d7"  # ៗ
COENG = "\u17d2"  # ជើង

# Phonetic Alternation Sets (L/R Swaps, Glottal/Liquid variations)
ALTERNATION_SETS = [
    {"ល", "រ", "ឡ"},
    {"ក", "គ"},
    {"ច", "ជ"},
    {"ត", "ទ"},
    {"ប", "ព"},
]

# Consonant Shifters (Muasikadonta / Treisap)
CONSONANT_SHIFTERS = {"\u17c9", "\u17ca"}  # ៉ , ៊

# Loanword Register Heuristics
FRANCO_PATTERNS = [r".*ស្ដ$", r".*ត៍$", r".*ហ្វ$", r".*ឡូ$", r".*ណាល់$"]

ENGLO_PATTERNS = [r".*ហ្វ្លូ.*", r".*ស្ដារ.*", r".*ប្រូ.*", r".*ហ៊ីត.*"]

# =====================================================================
# CORE INTELLIGENT DIGESTER CLASS
# =====================================================================


class KhmerExpressiveEngine:
    def __init__(self, known_lexicon_db: dict[str, dict[str, Any]] | None = None):
        """
        In-memory lexicon store for demonstration. In production, this proxies
        to Typesense / PostgreSQL.
        """
        self.lexicon_db = known_lexicon_db or {}
        self.unknown_telemetry: dict[str, int] = {}


clean_text = _svc_clean_text

strip_lek_to = _svc_strip_lek_to

generate_phonetic_variants = _svc_generate_phonetic_variants

detect_register_and_etymology = _svc_detect_register_and_etymology

digest_input = _svc_digest_input


# =====================================================================
# BATCH SEEDING ENGINE & TYPESENSE CONNECTOR
# =====================================================================


build_typesense_payload = _svc_build_typesense_payload


# Seed Dataset featuring Expressives, Franco-Khmer, and Km-English Rap Fusion
SEED_LEXICON_DATA = [
    # Expressives / Onomatopoeia
    {
        "headword": "ឡេឡឺ",
        "pos": "កិ.គុ.",
        "register": "expressive",
        "definition": "អាការធ្វើភ្នែកស្លឺៗ ឬធ្វើមិនដឹងមិនឮ ហាក់ដូចជាភ្លើៗអត់យល់ការណ៍។",
        "synonyms": ["ឡឺកី", "ឡឺៗ", "ភ្លើៗ"],
        "is_official_chuon_nath": False,
    },
    {
        "headword": "តេងតាងៗ",
        "pos": "កិ.គុ.",
        "register": "expressive",
        "definition": "សូរ ឬអាការយោលចុះឡើង ទយតយ រ揺រអាក់ រកទប់លំនឹងមិនបាន។",
        "synonyms": ["ទយតយ", "តោងតាង"],
        "is_official_chuon_nath": False,
    },
    # Franco-Khmer Influenced (Technical/Legal/Daily)
    {
        "headword": "ស៊ីញ៉េ",
        "pos": "កិ.",
        "register": "franco_khmer",
        "definition": "ចុះហត្ថលេខា (ក្លាយមកពីពាក្យបារាំង Signer)។",
        "synonyms": ["ចុះហត្ថលេខា", "ស៊ីញេ"],
        "is_official_chuon_nath": False,
    },
    {
        "headword": "កូដ",
        "pos": "ន.",
        "register": "franco_khmer",
        "definition": "ក្រម ឬច្បាប់ (ក្លាយមកពីពាក្យបារាំង Code ដូចជា Code Criminel)។",
        "synonyms": ["ក្រម", "ច្បាប់"],
        "is_official_chuon_nath": False,
    },
    # Km-English & Urban Rap Music Fusion
    {
        "headword": "ហ្វ្លូ",
        "pos": "ន./កិ.គុ.",
        "register": "km_english_fusion",
        "definition": "ជังหวៈ ឬលំហូរចង្វាក់នៃការច្រៀងរ៉ॅप (Flow)។",
        "synonyms": ["លំហូរ", "ចង្វាក់"],
        "is_official_chuon_nath": False,
    },
    {
        "headword": "ប្រូ",
        "pos": "ន.",
        "register": "km_english_fusion",
        "definition": "ពាក្យអំពាវនាវហៅមិត្តភក្តិប្រុសៗដោយရင်းស្និទ្ធ (Bro / Brother)។",
        "synonyms": ["បងប្រុស", "ពួកម៉ាក"],
        "is_official_chuon_nath": False,
    },
]

# =====================================================================
# DEMONSTRATION & RUNTIME TEST
# =====================================================================

if __name__ == "__main__":
    engine = KhmerExpressiveEngine()

    print("=== 1. DIGESTING BATCH SEED DATA WITH AUTOMATIC PHONETIC BRIDGING ===")
    prepared_documents = []
    for item in SEED_LEXICON_DATA:
        doc = build_typesense_payload(item, engine)
        prepared_documents.append(doc)
        # Register into local engine store
        engine.lexicon_db[doc["norm_headword"]] = doc

    print(f"Successfully processed {len(prepared_documents)} seed documents.")
    print(
        f"Sample Typesense Payload:\n{json.dumps(prepared_documents[0], ensure_ascii=False, indent=2)}\n"
    )

    print("=== 2. TESTING INTELLIGENT INPUT DIGESTER ===")
    test_queries = [
        "រេឬ",  # L/R Swap variant of ឡេឡឺ
        "តេងតាងៗ",  # Expressive with Lek To
        "ស៊ីញេ",  # Franco-Khmer variant
        "ហ្វ្លូ",  # Km-English Rap term
        "ឡឺកីកី",  # Unregistered slang variation
    ]

    for q in test_queries:
        result = engine.digest_input(q)
        print(f"Query: '{q}'")
        print(f" -> Normalized Root: {result['normalized_root']}")
        print(f" -> Register: {result['register_analysis']['primary_register']}")
        print(f" -> Phonetic Bridges Generated: {result['phonetic_variants']}")
        print(f" -> Known Term Match: {result['is_known_term']}")
        if not result["is_known_term"]:
            print(
                f" -> [TELEMETRY LOGGED] Flagged for Review (Hit Count: {result['telemetry']['hit_count']})"
            )
        print("-" * 60)
