from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import settings
from shared_lexicon_helpers import hash_user_ip as _canon_hash_user_ip

logger = logging.getLogger("km_lexicon.process_unmatched_logs")

UNMATCHED_LOG = REPO_ROOT / "unmatched_queries.jsonl"
STAGED_OUTPUT_DIR = REPO_ROOT / "data"
STAGED_OUTPUT_FILE = STAGED_OUTPUT_DIR / "staged_definitions.json"
DEFAULT_SEED_TERMS = ["ចំនង់ចំនូលចិត្ត", "កំត់ត្រា"]


def hash_user_ip(*args: Any, **kwargs: Any) -> Any:
    return _canon_hash_user_ip(*args, **kwargs)


def aggregate_unmatched_queries(
    min_occurrences: int = 3,
    log_path: Path = UNMATCHED_LOG,
) -> list[str]:
    """Streams unmatched query log file and returns high-frequency missing terms."""
    if min_occurrences < 1:
        msg = "min_occurrences must be at least 1"
        raise ValueError(msg)
    if not log_path.exists():
        return []

    counts: Counter[str] = Counter()
    with log_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line_str = line.strip()
            if not line_str:
                continue
            try:
                data = json.loads(line_str)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            query = str(data.get("query", "")).strip()
            if len(query) > 1:
                counts[query] += 1

    return [term for term, count in counts.items() if count >= min_occurrences]


def _build_fallback_entry(missing_term: str) -> dict[str, Any]:
    return {
        "word": missing_term,
        "phonetic_ipa": f"/{missing_term}/",
        "etymology": "Auto-Log Extraction / Unmatched Frequency Analysis",
        "definition_draft": (
            f"ពាក្យ «{missing_term}» ត្រូវបានស្វែងរកញឹកញាប់ ប៉ុន្តែពុំទាន់មានក្នុងទិន្នន័យបទដ្ឋាន។"
        ),
        "source": "Unmatched Query Aggregator",
        "status": "staged_for_review",
    }


def _create_genai_client(api_key: str) -> Any | None:
    try:
        from google import genai
    except ImportError:
        logger.warning("google-genai SDK not installed; using fallback templates.")
        return None
    return genai.Client(api_key=api_key)


def _request_gemini_draft(client: Any, missing_term: str) -> dict[str, Any] | None:
    from google.genai import types

    prompt = f"""You are Samdach Chuon Nath Lexicographical AI Agent.
Analyze the following Khmer search term that was NOT found in the dictionary index: "{missing_term}"

Provide a structured lexicographical definition draft in JSON mode matching this exact schema:
- word: string (the input missing term)
- phonetic_ipa: string (estimated IPA transcription)
- etymology: string (etymological origin e.g. Sanskrit, Pali, French, Neologism, Loanword, Native Khmer)
- definition_draft: string (concise summary definition in Khmer)"""

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2,
        ),
    )
    if not response.text:
        return None

    candidate = json.loads(response.text)
    if not isinstance(candidate, dict):
        return None

    return {
        "word": candidate.get("word", missing_term),
        "phonetic_ipa": candidate.get("phonetic_ipa", ""),
        "etymology": candidate.get("etymology", "Unknown"),
        "definition_draft": candidate.get(
            "definition_draft",
            "ទម្រង់ពាក្យកំពុងស្ថិតក្នុងការពិនិត្យ។",
        ),
        "source": "Gemini AI Log Enrichment",
        "status": "staged_for_review",
    }


async def generate_gemini_candidate_entry(
    missing_term: str,
    *,
    client: Any | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Generates a candidate dictionary draft via Gemini API or fallback template."""
    resolved_key = (
        api_key
        if api_key is not None
        else (settings.GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", ""))
    )
    active_client = (
        client
        if client is not None
        else (_create_genai_client(resolved_key) if resolved_key else None)
    )

    if active_client is not None:
        try:
            draft = await asyncio.to_thread(
                _request_gemini_draft, active_client, missing_term
            )
            if draft is not None:
                return draft
        except (json.JSONDecodeError, ValueError, RuntimeError, OSError) as err:
            logger.warning(
                "Gemini API fallback used for '%s': %s",
                missing_term,
                err,
            )

    return _build_fallback_entry(missing_term)


def _load_and_merge_staged(
    staged_file: Path,
    new_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    staged_file.parent.mkdir(parents=True, exist_ok=True)
    existing_staged: list[dict[str, Any]] = []

    if staged_file.exists():
        try:
            with staged_file.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, list):
                existing_staged = [item for item in loaded if isinstance(item, dict)]
        except json.JSONDecodeError:
            logger.warning(
                "Existing staged file '%s' had invalid JSON; starting fresh.",
                staged_file,
            )
            existing_staged = []

    existing_words = {
        item.get("word")
        for item in existing_staged
        if isinstance(item.get("word"), str)
    }
    for new_item in new_items:
        word = new_item.get("word")
        if isinstance(word, str) and word not in existing_words:
            existing_staged.append(new_item)
            existing_words.add(word)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(staged_file.parent),
        prefix=f".{staged_file.stem}_",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(existing_staged, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        tmp_path.replace(staged_file)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return existing_staged


async def process_unmatched_logs(
    min_occurrences: int = 3,
    *,
    max_concurrency: int = 4,
    log_path: Path = UNMATCHED_LOG,
    output_file: Path = STAGED_OUTPUT_FILE,
) -> list[dict[str, Any]]:
    """Aggregates unmatched query logs and writes deduplicated staged definitions."""
    if max_concurrency < 1:
        msg = "max_concurrency must be at least 1"
        raise ValueError(msg)

    candidate_terms = await asyncio.to_thread(
        aggregate_unmatched_queries,
        min_occurrences,
        log_path,
    )
    logger.info(
        "Found %d high-frequency unmatched terms (>= %d occurrences).",
        len(candidate_terms),
        min_occurrences,
    )

    terms_to_process = candidate_terms if candidate_terms else list(DEFAULT_SEED_TERMS)
    api_key = settings.GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", "")
    shared_client = _create_genai_client(api_key) if api_key else None
    semaphore = asyncio.Semaphore(max_concurrency)

    async def _enrich_term(term: str) -> dict[str, Any]:
        async with semaphore:
            logger.info("Generating draft for term: '%s'...", term)
            return await generate_gemini_candidate_entry(
                term,
                client=shared_client,
                api_key=api_key,
            )

    staged_results = await asyncio.gather(
        *(_enrich_term(term) for term in terms_to_process)
    )
    merged = await asyncio.to_thread(
        _load_and_merge_staged, output_file, list(staged_results)
    )
    logger.info(
        "Successfully wrote %d staged definitions to '%s'.",
        len(merged),
        output_file,
    )
    return merged


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Process unmatched query logs into staged entries."
    )
    parser.add_argument(
        "--min-occurrences",
        type=int,
        default=2,
        help="Minimum frequency threshold for unmatched queries",
    )
    parser.add_argument(
        "--max-concurrency",
        type=int,
        default=4,
        help="Maximum concurrent Gemini enrichment requests",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args()
    asyncio.run(
        process_unmatched_logs(
            min_occurrences=args.min_occurrences,
            max_concurrency=args.max_concurrency,
        ),
    )
