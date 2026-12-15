from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger("km_lexicon.copilot_cli")

HAPROXY_OLLAMA_URL = os.getenv(
    "OLLAMA_GENERATE_URL",
    "http://127.0.0.1:11435/api/generate",
)
DEFAULT_MODEL = os.getenv("OLLAMA_COPILOT_MODEL", "qwen2.5-coder:14b")


def _extract_fenced_code(raw_text: str) -> str:
    """Extracts code from ```python, ```sql, or generic ``` markdown fences."""
    text = raw_text.strip()
    for fence in ("```python", "```sql", "```"):
        if fence in text:
            after_fence = text.split(fence, 1)[1]
            return after_fence.split("```", 1)[0].strip()
    return text


def generate_artifact(
    prompt: str,
    model: str = DEFAULT_MODEL,
    *,
    endpoint_url: str = HAPROXY_OLLAMA_URL,
    timeout_s: float = 60.0,
    session: requests.Session | None = None,
) -> str:
    """Queries local Ollama via HAProxy gateway to draft ingestion scripts or dbt models."""
    if not prompt.strip():
        msg = "Prompt must be a non-empty string."
        raise ValueError(msg)

    system_prompt = (
        "You are an expert data engineering copilot for the km_lexicon project. "
        "Generate clean, production-grade Python scripts or dbt models based on user "
        "instructions. Return ONLY valid code inside markdown fences."
    )
    payload: dict[str, Any] = {
        "model": model,
        "prompt": f"{system_prompt}\n\nUser Request: {prompt}",
        "stream": False,
    }

    logger.info("[Copilot] Connecting to local inference cluster (%s)...", model)
    active_session = session or requests.Session()
    owns_session = session is None

    try:
        response = active_session.post(endpoint_url, json=payload, timeout=timeout_s)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            msg = "Unexpected JSON response format from local LLM gateway."
            raise TypeError(msg)

        raw_response = str(data.get("response", ""))
        extracted = _extract_fenced_code(raw_response)
        if not extracted:
            msg = "LLM gateway returned an empty code artifact."
            raise ValueError(msg)
        return extracted
    finally:
        if owns_session:
            active_session.close()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="km_lexicon Data Engineering Copilot CLI",
    )
    parser.add_argument(
        "prompt",
        type=str,
        help="Natural language instruction for script or dbt model generation",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Destination filepath to save the reviewed artifact",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help="Local Ollama model to use",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Accept and write artifact without interactive confirmation prompt",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    logger.info("[Copilot] Processing request: '%s'", args.prompt)

    try:
        code_artifact = generate_artifact(args.prompt, model=args.model)
    except (requests.RequestException, TypeError, ValueError, OSError) as err:
        logger.error("[Error] Failed to communicate with local LLM gateway: %s", err)
        return 1

    logger.info(
        "\n--- [Generated Artifact Preview for Review] ---\n%s\n---", code_artifact
    )

    accepted = args.yes
    if not accepted:
        choice = (
            input("Do you want to accept and save this artifact? [y/N]: ")
            .strip()
            .lower()
        )
        accepted = choice == "y"

    if accepted:
        out_path: Path = args.output
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(code_artifact + "\n", encoding="utf-8")
        logger.info("[Success] Artifact successfully saved to '%s'", out_path)
        return 0

    logger.info("[Abort] Artifact discarded by human operator.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
