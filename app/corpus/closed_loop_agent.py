from __future__ import annotations

import ast
import logging
import os
import time
import traceback
from dataclasses import dataclass, field
from typing import Any

import requests

logger = logging.getLogger("km_lexicon.closed_loop_agent")

DEFAULT_HA_PROXY_OLLAMA_URL = os.getenv(
    "OLLAMA_GENERATE_URL",
    "http://127.0.0.1:11435/api/generate",
)
DEFAULT_FALLBACK_OLLAMA_URL = os.getenv(
    "OLLAMA_FALLBACK_URL",
    "http://127.0.0.1:11434/api/generate",
)
DEFAULT_MODEL_NAME = os.getenv("OLLAMA_PATCH_MODEL", "qwen2.5-coder:3b")


@dataclass
class AgentExecutionSummary:
    """Tracks self-healing execution outcome and iteration telemetry."""

    task_name: str
    success: bool
    attempts: int
    patches_applied: int
    elapsed_seconds: float
    namespace: dict[str, Any] = field(default_factory=dict)


def _extract_python_code(raw_response: str) -> str:
    """Extracts Python code from fenced markdown blocks or plain text."""
    text = raw_response.strip()
    if "```python" in text:
        return text.split("```python", 1)[1].split("```", 1)[0].strip()
    if "```" in text:
        return text.split("```", 1)[1].split("```", 1)[0].strip()
    return text


def _validate_python_syntax(code: str) -> None:
    """Validates that candidate code parses cleanly as Python AST."""
    if not code.strip():
        msg = "LLM returned an empty code patch."
        raise ValueError(msg)
    ast.parse(code)


class ClosedLoopAgent:
    """Automates error ingestion, contextual patching via local LLM, and iterative re-execution."""

    def __init__(
        self,
        max_iterations: int = 2,
        *,
        ollama_url: str = DEFAULT_HA_PROXY_OLLAMA_URL,
        fallback_url: str | None = DEFAULT_FALLBACK_OLLAMA_URL,
        model_name: str = DEFAULT_MODEL_NAME,
        timeout_s: float = 30.0,
        session: requests.Session | None = None,
    ) -> None:
        if max_iterations < 1:
            msg = "max_iterations must be at least 1"
            raise ValueError(msg)
        if timeout_s <= 0:
            msg = "timeout_s must be greater than 0"
            raise ValueError(msg)

        self.max_iterations = max_iterations
        self.ollama_url = ollama_url
        self.fallback_url = fallback_url
        self.model_name = model_name
        self.timeout_s = timeout_s
        self._session = session or requests.Session()
        self.last_summary: AgentExecutionSummary | None = None

    def _post_generate(self, url: str, payload: dict[str, Any]) -> str:
        response = self._session.post(url, json=payload, timeout=self.timeout_s)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            msg = "Unexpected JSON response format from Ollama endpoint"
            raise TypeError(msg)
        return str(data.get("response", ""))

    def _fetch_llm_patch(self, failing_code: str, error_trace: str) -> str:
        prompt = (
            "You are an expert Python data engineer for the km_lexicon pipeline. "
            "The following Python code failed with an exception. Fix the code and "
            "return ONLY valid Python code inside a single ```python code block.\n\n"
            f"Failing Code:\n{failing_code}\n\n"
            f"Error Traceback:\n{error_trace}\n"
        )
        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": False,
        }

        endpoints = [self.ollama_url]
        if self.fallback_url and self.fallback_url != self.ollama_url:
            endpoints.append(self.fallback_url)

        last_err: Exception | None = None
        for endpoint in endpoints:
            try:
                raw_text = self._post_generate(endpoint, payload)
                candidate = _extract_python_code(raw_text)
                _validate_python_syntax(candidate)
                logger.info(
                    "[Agent] Received and syntax-validated patch from %s (%s).",
                    endpoint,
                    self.model_name,
                )
                return candidate
            except (
                requests.RequestException,
                TypeError,
                ValueError,
                SyntaxError,
            ) as err:
                last_err = err
                logger.warning(
                    "[Agent] Patch attempt via %s failed: %s",
                    endpoint,
                    err,
                )

        msg = f"Failed to fetch valid LLM patch from local gateway: {last_err}"
        logger.error("[Agent] %s", msg)
        raise RuntimeError(msg) from last_err

    def run_with_self_healing(
        self,
        task_name: str,
        code_snippet: str,
        execution_env: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        current_code = code_snippet
        base_globals = dict(execution_env or {})
        patches_applied = 0

        for iteration in range(1, self.max_iterations + 1):
            logger.info(
                "[Agent] Executing '%s' (Attempt %d/%d)...",
                task_name,
                iteration,
                self.max_iterations,
            )
            try:
                # Isolate per-attempt globals and locals so failed runs do not leak state
                attempt_globals = dict(base_globals)
                local_namespace: dict[str, Any] = {}
                exec(current_code, attempt_globals, local_namespace)  # noqa: S102
                elapsed = time.monotonic() - started_at
                self.last_summary = AgentExecutionSummary(
                    task_name=task_name,
                    success=True,
                    attempts=iteration,
                    patches_applied=patches_applied,
                    elapsed_seconds=round(elapsed, 4),
                    namespace=local_namespace,
                )
                logger.info(
                    "[Agent] Task '%s' completed successfully in %.2fs.",
                    task_name,
                    elapsed,
                )
                return local_namespace

            except Exception as err:
                error_msg = traceback.format_exc()
                logger.error(
                    "[Agent] Runtime failure caught on attempt %d:\n%s",
                    iteration,
                    error_msg,
                )

                if iteration >= self.max_iterations:
                    elapsed = time.monotonic() - started_at
                    self.last_summary = AgentExecutionSummary(
                        task_name=task_name,
                        success=False,
                        attempts=iteration,
                        patches_applied=patches_applied,
                        elapsed_seconds=round(elapsed, 4),
                    )
                    msg = (
                        f"Self-healing exhausted for '{task_name}' "
                        f"after {iteration} attempts."
                    )
                    raise RuntimeError(msg) from err

                logger.info(
                    "[Agent] Requesting contextual patch from local Ollama model..."
                )
                current_code = self._fetch_llm_patch(current_code, error_msg)
                patches_applied += 1

        msg = f"Unexpected exit from self-healing loop for '{task_name}'."
        raise RuntimeError(msg)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    agent = ClosedLoopAgent()
    logger.info(
        "ClosedLoopAgent initialized (max_iterations=%d, model=%s, endpoint=%s).",
        agent.max_iterations,
        agent.model_name,
        agent.ollama_url,
    )


if __name__ == "__main__":
    main()
