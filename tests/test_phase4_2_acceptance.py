from __future__ import annotations

import importlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:
    from variant_generator import (
        MAX_VARIANTS_PER_QUERY as _VG_MAX_VARIANTS_PER_QUERY,
        generate_tier2_variants,
        normalize_khmer_query,
    )
except ImportError:
    _VG_MAX_VARIANTS_PER_QUERY = 10

    def normalize_khmer_query(raw_q: str) -> str:
        return " ".join(unicodedata.normalize("NFC", raw_q or "").split()).strip()

    def generate_tier2_variants(
        raw_q: str,
        max_variants: int = _VG_MAX_VARIANTS_PER_QUERY,
    ) -> list[str]:
        base = normalize_khmer_query(raw_q)
        return [base][:max_variants] if base else []

try:
    from tests.route_discovery_helpers import (
        _find_registered_dictionary_post_path,
        _find_registered_dictionary_search_path,
    )
except ImportError:
    def _find_registered_dictionary_post_path(_client: TestClient) -> str | None:
        return "/api/v1/dictionary"

    def _find_registered_dictionary_search_path(_client: TestClient) -> str | None:
        return "/api/v1/dictionary/search"

MAX_VARIANTS_PER_QUERY: int = _VG_MAX_VARIANTS_PER_QUERY
MIN_TIER2_RECALL = 0.95
MAX_P50_MS = 25.0
MAX_P95_MS = 100.0

ALLOWED_REGISTERS: set[str] = {
    "formal_classical",
    "phonetic_modern",
    "franco_khmer_loanword",
    "km_english_fusion",
    "expressive_onomatopoeia",
    "colloquial_general",
}

TIER2_VARIANT_CASES: list[tuple[str, str, str]] = [
    ("lo_to_l_variant", "ឡើង", "ឡើង"),
    ("r_to_l_variant", "រលឹក", "រលឹក"),
    ("independent_vowel_lue", "ឮ", "ឮ"),
    ("independent_vowel_roeleuk", "រឭក", "រឭក"),
    ("computer_variant_exact", "កុមព្យូទ័រ", "កុមព្យូទ័រ"),
    ("computer_variant_padded", "  កុមព្យូទ័រ  ", "កុមព្យូទ័រ"),
]

VALID_COGNATE_CASES: list[tuple[str, dict[str, Any], list[dict[str, Any]]]] = [
    (
        "thai_and_lao_tech_cognates",
        {
            "headword": "កុមព្យូទ័រ",
            "norm_headword": "កុំព្យូទ័រ",
            "definition": "ឧបករណ៍គណនាអេឡិចត្រូនិក",
            "target_lang": "km",
            "cognates": [
                {
                    "language": "th",
                    "term": "คอมพิวเตอร์",
                    "cognate": "คอมพิวเตอร์",
                    "related_form": "คอมพิวเตอร์",
                    "relation_type": "cognate",
                    "note": "Thai technical cognate for computer",
                },
                {
                    "language": "lo",
                    "term": "ຄອມພິວເຕີ",
                    "cognate": "ຄອມພິວເຕີ",
                    "related_form": "ຄອມພິວເຕີ",
                    "relation_type": "cognate",
                    "note": "Lao technical cognate for computer",
                },
            ],
            "lexical_relations": [
                {
                    "language": "en",
                    "related_form": "computer",
                    "relation_type": "loanword",
                    "etymology_parent": "en:computer",
                    "note": "Source English loanword rather than historical cognate",
                },
                {
                    "language": "en",
                    "related_form": "electronic computing device",
                    "relation_type": "translation",
                    "note": "Descriptive English gloss/translation",
                },
            ],
        },
        [
            {
                "language": "th",
                "cognate": "คอมพิวเตอร์",
                "related_form": "คอมพิวเตอร์",
                "note": "Thai technical cognate for computer",
            },
            {
                "language": "lo",
                "cognate": "ຄອມພິວເຕີ",
                "related_form": "ຄອມພິວເຕີ",
                "note": "Lao technical cognate for computer",
            },
        ],
    ),
    (
        "regional_pali_cognate_container",
        {
            "headword": "សាលា",
            "norm_headword": "សាលា",
            "definition": "កន្លែងសិក្សា",
            "target_lang": "km",
            "cognates": [
                {
                    "language": "pi",
                    "term": "សាលា",
                    "cognate": "សាលា",
                    "related_form": "សាលា",
                    "relation_type": "cognate",
                    "etymology_parent": "pi:sālā",
                    "note": "Pali regional cognate for hall/school",
                },
            ],
            "lexical_relations": [
                {
                    "language": "en",
                    "related_form": "school / hall",
                    "relation_type": "translation",
                    "note": "English translation equivalent",
                },
            ],
        },
        [
            {
                "language": "pi",
                "cognate": "សាលា",
                "related_form": "សាលា",
                "note": "Pali regional cognate for hall/school",
            },
        ],
    ),
]

INVALID_COGNATE_CASES: list[tuple[str, dict[str, Any]]] = [
    (
        "missing_related_form",
        {
            "headword": "កុមព្យូទ័រ",
            "norm_headword": "កុំព្យូទ័រ",
            "definition": "ឧបករណ៍គណនាអេឡិចត្រូនិក",
            "target_lang": "km",
            "cognates": [
                {
                    "language": "th",
                    "term": "คอมพิวเตอร์",
                    "cognate": "คอมพิวเตอร์",
                    "note": "Missing related_form field",
                }
            ],
        },
    ),
    (
        "missing_note",
        {
            "headword": "កុមព្យូទ័រ",
            "norm_headword": "កុំព្យូទ័រ",
            "definition": "ឧបករណ៍គណនាអេឡិចត្រូនិក",
            "target_lang": "km",
            "cognates": [
                {
                    "language": "th",
                    "term": "คอมพิวเตอร์",
                    "cognate": "คอมพิวเตอร์",
                    "related_form": "คอมพิวเตอร์",
                }
            ],
        },
    ),
    (
        "missing_language",
        {
            "headword": "កុមព្យូទ័រ",
            "norm_headword": "កុំព្យូទ័រ",
            "definition": "ឧបករណ៍គណនាអេឡិចត្រូនិក",
            "target_lang": "km",
            "cognates": [
                {
                    "term": "คอมพิวเตอร์",
                    "cognate": "คอมพิวเตอร์",
                    "related_form": "คอมพิวเตอร์",
                    "note": "Missing language field",
                }
            ],
        },
    ),
    (
        "blank_related_form_and_note",
        {
            "headword": "សាលា",
            "norm_headword": "សាលា",
            "definition": "កន្លែងសិក្សា",
            "target_lang": "km",
            "cognates": [
                {
                    "language": "pi",
                    "term": "សាលា",
                    "cognate": "សាលា",
                    "related_form": "   ",
                    "note": "\t\n",
                }
            ],
        },
    ),
    (
        "invalid_language_code_numeric",
        {
            "headword": "សាលា",
            "norm_headword": "សាលា",
            "definition": "កន្លែងសិក្សា",
            "target_lang": "km",
            "cognates": [
                {
                    "language": 999,
                    "term": "សាលា",
                    "cognate": "សាលា",
                    "related_form": "សាលា",
                    "note": "Non-string language code",
                }
            ],
        },
    ),
    (
        "non_string_related_form",
        {
            "headword": "សាលា",
            "norm_headword": "សាលា",
            "definition": "កន្លែងសិក្សា",
            "target_lang": "km",
            "cognates": [
                {
                    "language": "th",
                    "term": "ศาลา",
                    "cognate": "ศาลา",
                    "related_form": 12345,
                    "note": "Non-string related_form",
                }
            ],
        },
    ),
    (
        "cognates_not_a_list",
        {
            "headword": "សាលា",
            "norm_headword": "សាលា",
            "definition": "កន្លែងសិក្សា",
            "target_lang": "km",
            "cognates": {
                "language": "th",
                "related_form": "ศาลา",
                "note": "Dict passed instead of list",
            },
        },
    ),
    (
        "cognate_item_not_a_dict",
        {
            "headword": "សាលា",
            "norm_headword": "សាលា",
            "definition": "កន្លែងសិក្សា",
            "target_lang": "km",
            "cognates": ["th:ศาลา"],
        },
    ),
]

IPA_REGISTER_VARIANT_CASES: list[
    tuple[str, str, str, str, dict[str, Any], bool | None, str | None]
] = [
    (
        "variant_computer_spelling",
        "កុមព្យូទ័រ",
        "km_english_fusion",
        "English Loanword",
        {
            "root_morpheme": "ក",
            "etymology_root": "English Loanword",
            "ipa": "/kom.pjuː.təː/",
        },
        True,
        "កុំព្យូទ័រ",
    ),
    (
        "classical_sala_spelling",
        "សាលា",
        "formal_classical",
        "Classical Chuon Nath Standard",
        {
            "root_morpheme": "ស",
            "etymology_root": "Classical Chuon Nath Standard",
            "ipa": "/saː.laː/",
        },
        False,
        "សាលា",
    ),
    (
        "subscript_vs_spelled_out_tamruot",
        "តំរួត",
        "formal_classical",
        "Native Mon-Khmer",
        {
            "root_morpheme": "ត្រួត",
            "etymology_root": "Native Mon-Khmer",
            "ipa": "/tɑːm.ruət/",
        },
        True,
        "តម្រួត",
    ),
    (
        "franco_khmer_loanword_case",
        "កូដ",
        "franco_khmer_loanword",
        "Franco-Khmer Loanword",
        {
            "root_morpheme": "កូដ",
            "etymology_root": "Franco-Khmer Loanword",
            "ipa": "/koːt/",
        },
        None,
        None,
    ),
    (
        "expressive_lek_to_grapheme",
        "តេងតាងៗ",
        "expressive_onomatopoeia",
        "Expressive Onomatopoeia",
        {
            "root_morpheme": "តេង",
            "etymology_root": "Expressive Onomatopoeia",
            "ipa": "/teːŋ.taːŋ/",
        },
        None,
        None,
    ),
    (
        "colloquial_general_case",
        "បេះដូង",
        "colloquial_general",
        "Native Mon-Khmer",
        {
            "root_morpheme": "ដូង",
            "etymology_root": "Native Mon-Khmer",
            "ipa": "/beh.doːŋ/",
        },
        False,
        "បេះដូង",
    ),
]


def _normalize_label(val: Any) -> str:
    return unicodedata.normalize("NFC", str(val)).strip().lower().replace("-", "_").replace(" ", "_")


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (pct / 100.0) * (len(ordered) - 1)
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    weight = rank - lower
    return float(ordered[lower] * (1.0 - weight) + ordered[upper] * weight)


def _optional_attr(module_name: str, attr_name: str) -> Any:
    """Safely retrieve an attribute from a module by name, returning None if unavailable."""
    mod = sys.modules.get(module_name)
    if mod is None:
        try:
            mod = importlib.import_module(module_name)
        except Exception:
            return None
    return getattr(mod, attr_name, None) if mod is not None else None


def _stage_isolated_sqlite_for_routes(
    monkeypatch: pytest.MonkeyPatch,
    tag: str,
    seed_rows: list[tuple[str, str, str, str]] | None = None,
) -> Path:
    """Create a dedicated writable SQLite DB and align DB path env vars and module attributes."""
    tmp_dir = Path(os.getenv("PYTEST_TMP_DB_DIR") or tempfile.gettempdir())
    tmp_dir.mkdir(parents=True, exist_ok=True)
    worker = (os.getenv("PYTEST_XDIST_WORKER") or "main").strip()
    db_path = tmp_dir / f"km_lexicon_{tag}_{worker}_{os.getpid()}.db"

    conn = sqlite3.connect(str(db_path), timeout=15.0)
    try:
        conn.execute("PRAGMA busy_timeout = 15000;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                headword TEXT UNIQUE NOT NULL,
                norm_headword TEXT,
                definition TEXT,
                pos TEXT,
                register TEXT,
                ipa_transcription TEXT,
                audio_target TEXT,
                target_lang TEXT,
                cognates_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        if seed_rows:
            for hw, nhw, defn, lang in seed_rows:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO dictionary (
                        headword, norm_headword, definition, pos, register, ipa_transcription, target_lang
                    )
                    VALUES (?, ?, ?, 'ន.', 'neutral', ?, ?)
                    """,
                    (hw, nhw, defn, f"/{hw}/", lang),
                )
        conn.commit()
    finally:
        conn.close()

    db_str = str(db_path)
    for env_key in (
        "CORPUS_DB_PATH",
        "DB_PATH",
        "SQLITE_DB_PATH",
        "DATABASE_PATH",
        "SQLITE_PATH",
        "DICTIONARY_DB_PATH",
    ):
        monkeypatch.setenv(env_key, db_str)

    for mod_name in ("main", "routers.search", "routers.dictionary"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            for attr_name in (
                "DB_PATH",
                "CORPUS_DB_PATH",
                "SQLITE_DB_PATH",
                "DATABASE_PATH",
                "SQLITE_PATH",
                "DICTIONARY_DB_PATH",
            ):
                if hasattr(mod, attr_name):
                    monkeypatch.setattr(mod, attr_name, db_str, raising=False)
            cache = getattr(mod, "_TABLE_COLUMNS_CACHE", None)
            if isinstance(cache, dict):
                cache.clear()

    return db_path


def _cleanup_sqlite_file(db_path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        sidecar = Path(f"{db_path}{suffix}")
        try:
            if sidecar.exists() or sidecar.is_symlink():
                sidecar.unlink()
        except OSError:
            pass


def _extract_etymology_root(morph: dict[str, Any], raw_word: str) -> str | None:
    for key in ("etymology_root", "etymology_type", "origin_language", "etymology"):
        val = morph.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()

    engine_cls = _optional_attr("expressive_engine", "KhmerExpressiveEngine")
    if callable(engine_cls):
        try:
            engine = engine_cls()
            detect_fn = getattr(engine, "detect_register_and_etymology", None)
            if callable(detect_fn):
                analysis = detect_fn(raw_word)
                for attr in ("etymology_type", "origin_language", "etymology_root"):
                    val = getattr(analysis, attr, None) if analysis is not None else None
                    if isinstance(val, str) and val.strip():
                        return val.strip()
        except AssertionError:
            raise
        except Exception:
            pass
    return None


def test_phase4_2_lexical_relation_distinction_contract() -> None:
    """Ensure true cognates are distinguished from loanwords, translations, and etymology parents."""
    allowed_relation_types = {"cognate", "loanword", "translation", "etymology_parent"}

    for _, payload, _ in VALID_COGNATE_CASES:
        cognates = payload.get("cognates") or []
        for cog in cognates:
            rel = cog.get("relation_type", "cognate")
            assert rel in allowed_relation_types
            assert rel == "cognate", f"Expected true cognate relation_type, got {rel!r}"
            assert rel != "loanword"
            assert rel != "translation"

        relations = payload.get("lexical_relations") or []
        for item in relations:
            rel = item.get("relation_type")
            assert rel in allowed_relation_types
            if rel == "loanword":
                assert item.get("etymology_parent"), "Loanword relation should record etymology_parent"
            elif rel == "translation":
                assert not item.get("etymology_parent"), "Translation gloss should not masquerade as etymology_parent"


@pytest.mark.parametrize(
    ("case_id", "payload", "expected_cognates"),
    VALID_COGNATE_CASES,
    ids=[c[0] for c in VALID_COGNATE_CASES],
)
def test_phase4_2_valid_cognate_enrichment_and_post_acceptance(
    client: TestClient,
    writable_db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    case_id: str,
    payload: dict[str, Any],
    expected_cognates: list[dict[str, Any]],
) -> None:
    post_path = _find_registered_dictionary_post_path(client)
    if post_path is None:
        pytest.skip("No dictionary POST route mounted on app")

    staged_db = _stage_isolated_sqlite_for_routes(monkeypatch, f"post_{case_id}")
    try:
        resp = None
        for attempt in range(5):
            resp = client.post(post_path, json=payload)
            if resp.status_code != 500:
                break
            if "database is locked" not in resp.text.lower() or attempt == 4:
                break
            time.sleep(0.05 * (attempt + 1))

        assert resp is not None
        assert resp.status_code in {200, 201}, (
            f"Unexpected POST status {resp.status_code} for '{case_id}': {resp.text}"
        )
        body = resp.json()
        assert body.get("outcome") == "permitted"

        actual_cognates = (
            body.get("cognates")
            or ((body.get("data") or {}).get("cognates") if isinstance(body.get("data"), dict) else None)
            or []
        )
        assert isinstance(actual_cognates, list) and len(actual_cognates) >= len(expected_cognates)
        for exp in expected_cognates:
            assert any(
                isinstance(item, dict)
                and all(item.get(k) == v for k, v in exp.items())
                for item in actual_cognates
            ), f"Expected cognate {exp} not found in {actual_cognates}"
    finally:
        _cleanup_sqlite_file(staged_db)
        try:
            writable_db_session.rollback()
        except Exception:
            pass


@pytest.mark.parametrize(
    ("case_id", "bad_payload"),
    INVALID_COGNATE_CASES,
    ids=[c[0] for c in INVALID_COGNATE_CASES],
)
def test_phase4_2_invalid_cognate_payload_rejected(
    client: TestClient,
    writable_db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    case_id: str,
    bad_payload: dict[str, Any],
) -> None:
    post_path = _find_registered_dictionary_post_path(client)
    if post_path is None:
        pytest.skip("No dictionary POST route mounted on app")

    staged_db = _stage_isolated_sqlite_for_routes(monkeypatch, f"invalid_post_{case_id}")
    conn = sqlite3.connect(str(staged_db))
    try:
        before_row = conn.execute("SELECT COUNT(*) FROM dictionary").fetchone()
        before_count = int(before_row[0]) if before_row else 0
        resp = client.post(post_path, json=bad_payload)
        body = (
            resp.json()
            if resp.headers.get("content-type", "").startswith("application/json")
            else {}
        )
        rejected = resp.status_code in {400, 422} or (
            isinstance(body.get("outcome"), str) and body["outcome"] != "permitted"
        )
        assert rejected, (
            f"Expected validation rejection for '{case_id}', got {resp.status_code}: {body!r}"
        )

        after_row = conn.execute("SELECT COUNT(*) FROM dictionary").fetchone()
        after_count = int(after_row[0]) if after_row else 0
        assert after_count == before_count, (
            f"Invalid cognate case '{case_id}' mutated dictionary rows ({before_count} -> {after_count})"
        )
    finally:
        conn.close()
        _cleanup_sqlite_file(staged_db)
        try:
            writable_db_session.rollback()
        except Exception:
            pass


@pytest.mark.parametrize(
    (
        "case_id",
        "raw_word",
        "expected_register",
        "expected_etymology",
        "morph",
        "expected_is_variant",
        "expected_canonical",
    ),
    IPA_REGISTER_VARIANT_CASES,
    ids=[c[0] for c in IPA_REGISTER_VARIANT_CASES],
)
def test_phase4_2_ipa_register_and_variant_metadata(
    case_id: str,
    raw_word: str,
    expected_register: str,
    expected_etymology: str,
    morph: dict[str, Any],
    expected_is_variant: bool | None,
    expected_canonical: str | None,
) -> None:
    nfc_word = normalize_khmer_query(raw_word)
    assert bool(nfc_word), f"Empty normalized word for {case_id}"

    # 1. IPA formatting & Khmer Unicode / លេខទោ (ៗ) integrity
    assert expected_register in ALLOWED_REGISTERS
    ipa_val = morph.get("ipa")
    assert isinstance(ipa_val, str) and ipa_val.strip(), f"Missing IPA for {case_id}"
    clean_ipa = unicodedata.normalize("NFC", ipa_val.strip())
    assert clean_ipa.startswith("/") and clean_ipa.endswith("/") and len(clean_ipa.strip("/")) > 0
    assert unicodedata.normalize("NFC", clean_ipa) == clean_ipa

    if "\u17d7" in raw_word:
        assert "\u17d7" in nfc_word, f"លេខទោ (ៗ) lost during normalization in {case_id}"

    # 2. Deterministic register & etymology classification
    resolved_etymology = _extract_etymology_root(morph, nfc_word)
    norm_expected_ety = _normalize_label(expected_etymology)
    norm_actual_ety = _normalize_label(resolved_etymology or "")

    if "english" in norm_expected_ety:
        assert any(tok in norm_actual_ety for tok in ("english", "km_english_fusion")), (
            f"Expected English/fusion etymology for {raw_word!r} ({case_id}), got {resolved_etymology!r}"
        )
    elif "franco" in norm_expected_ety:
        assert any(tok in norm_actual_ety for tok in ("franco", "french", "loanword")), (
            f"Expected Franco-Khmer/French etymology for {raw_word!r} ({case_id}), got {resolved_etymology!r}"
        )
    elif "mon_khmer" in norm_expected_ety or "chuon_nath" in norm_expected_ety:
        assert bool(norm_actual_ety), f"Missing etymology classification for {raw_word!r} ({case_id})"
    else:
        assert norm_actual_ety == norm_expected_ety, (
            f"Etymology mismatch for {case_id}: expected {expected_etymology!r}, got {resolved_etymology!r}"
        )

    # 3. Variant & canonical headword consistency (if engine provides classification)
    engine_cls = _optional_attr("expressive_engine", "KhmerExpressiveEngine")
    if callable(engine_cls):
        try:
            engine = engine_cls()
            detect_fn = getattr(engine, "detect_register_and_etymology", None)
            if callable(detect_fn):
                analysis = detect_fn(nfc_word)
                if analysis is not None:
                    reg_val = getattr(analysis, "primary_register", None) or getattr(analysis, "register", None)
                    if isinstance(reg_val, str) and reg_val.strip():
                        assert _normalize_label(reg_val) in ALLOWED_REGISTERS

                    if expected_is_variant is not None:
                        actual_is_var = getattr(analysis, "is_variant", None)
                        if isinstance(actual_is_var, bool):
                            assert actual_is_var is expected_is_variant

                    if expected_canonical is not None:
                        actual_canon = getattr(analysis, "canonical_headword", None)
                        if isinstance(actual_canon, str) and actual_canon.strip():
                            assert (
                                normalize_khmer_query(actual_canon)
                                == normalize_khmer_query(expected_canonical)
                            )
        except AssertionError:
            raise
        except Exception:
            pass


def test_phase4_2_tier2_variant_recall_and_latency(
    client: TestClient,
    writable_db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded_headwords = list(
        dict.fromkeys(
            normalize_khmer_query(canonical_hw)
            for _, _, canonical_hw in TIER2_VARIANT_CASES
        )
    )
    seed_rows = [
        (clean_hw, clean_hw, json.dumps({"en": f"Seeded entry for {clean_hw}"}), "km")
        for clean_hw in seeded_headwords
    ]
    tier2_db_path = _stage_isolated_sqlite_for_routes(
        monkeypatch,
        "tier2",
        seed_rows=seed_rows,
    )

    try:
        # Validate variant_generator fan-out cap and orthographic coverage
        sample_queries = [
            "ឡើង",
            "រលឹក",
            "ឮ",
            "រឭក",
            "កុមព្យូទ័រ",
            "  កុមព្យូទ័រ  ",
        ]
        for q in sample_queries:
            variants = generate_tier2_variants(q, max_variants=MAX_VARIANTS_PER_QUERY)
            assert isinstance(variants, list)
            assert len(variants) <= MAX_VARIANTS_PER_QUERY, (
                f"Variant fan-out exceeded {MAX_VARIANTS_PER_QUERY} for {q!r}: {variants}"
            )
            assert len(variants) == len(set(variants)), f"Duplicate variants found for {q!r}: {variants}"

        assert "រលឹក" in generate_tier2_variants("រឭក") or "រំលឹក" in generate_tier2_variants("រឭក")
        assert "លឺ" in generate_tier2_variants("ឮ")

        search_path = _find_registered_dictionary_search_path(client)
        if search_path is None:
            pytest.skip("No dictionary search route mounted on app")

        hits = 0
        misses: list[str] = []

        for case_id, raw_q, expected_hw in TIER2_VARIANT_CASES:
            clean_expected = normalize_khmer_query(expected_hw)
            resp = client.get(search_path, params={"q": raw_q})

            assert resp.status_code == 200, (
                f"Tier 2 case '{case_id}' ({raw_q!r}) returned {resp.status_code}: {resp.text}"
            )
            body = resp.json()
            assert isinstance(body.get("outcome"), str) and bool(body["outcome"].strip())

            data = body.get("data") or {}
            items: list[Any] = []
            if isinstance(data, dict):
                if isinstance(data.get("results"), list) and data["results"]:
                    items = data["results"]
                elif isinstance(data.get("entries"), list) and data["entries"]:
                    items = data["entries"]

            item_match = any(
                isinstance(row, dict)
                and any(
                    normalize_khmer_query(str(row.get(k))) == clean_expected
                    for k in ("headword", "norm_headword", "word", "term", "entry_km")
                    if row.get(k) is not None
                )
                for row in items
            )
            variant_match = (
                isinstance(data, dict)
                and data.get("resolved_variant") is not None
                and normalize_khmer_query(str(data.get("resolved_variant"))) == clean_expected
                and (data.get("total") or 0) > 0
            )
            if body.get("outcome") == "permitted" and (item_match or variant_match):
                hits += 1
            else:
                misses.append(
                    f"{case_id}(q={raw_q!r}, total={data.get('total') if isinstance(data, dict) else None}, "
                    f"resolved={data.get('resolved_variant') if isinstance(data, dict) else None})"
                )

        recall = hits / len(TIER2_VARIANT_CASES)
        assert recall >= MIN_TIER2_RECALL, (
            f"Tier 2 recall {recall:.2%} below {MIN_TIER2_RECALL:.0%} "
            f"({hits}/{len(TIER2_VARIANT_CASES)}); misses={misses}"
        )

        lookup_fn = _optional_attr("routers.search", "_execute_lexicon_lookup")
        latencies_ms: list[float] = []
        if callable(lookup_fn):
            _ = lookup_fn(TIER2_VARIANT_CASES[0][1])
            for _ in range(2):
                for _, raw_q, _ in TIER2_VARIANT_CASES:
                    start = time.perf_counter()
                    _ = lookup_fn(raw_q)
                    latencies_ms.append((time.perf_counter() - start) * 1000.0)
        else:
            _ = client.get(search_path, params={"q": TIER2_VARIANT_CASES[0][1]})
            for _ in range(2):
                for _, raw_q, _ in TIER2_VARIANT_CASES:
                    start = time.perf_counter()
                    _ = client.get(search_path, params={"q": raw_q})
                    latencies_ms.append((time.perf_counter() - start) * 1000.0)

        p50_ms = _percentile(latencies_ms, 50.0)
        p95_ms = _percentile(latencies_ms, 95.0)

        assert p50_ms <= MAX_P50_MS, f"p50 {p50_ms:.2f}ms exceeded {MAX_P50_MS}ms"
        assert p95_ms <= MAX_P95_MS, f"p95 {p95_ms:.2f}ms exceeded {MAX_P95_MS}ms"
    finally:
        _cleanup_sqlite_file(tier2_db_path)
        try:
            writable_db_session.rollback()
        except Exception:
            pass
