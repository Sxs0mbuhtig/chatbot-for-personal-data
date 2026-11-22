#!/usr/bin/env python3
import logging
import traceback
import requests
import json
from typing import Callable, Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.closed_loop_agent")

HAProxy_OLLAMA_URL = "http://127.0.0.1:11435/api/generate"
MODEL_NAME = "qwen2.5-coder:3b"

class ClosedLoopAgent:
    """Automates error ingestion, contextual patching via local LLM, and iterative re-execution."""

    def __init__(self, max_iterations: int = 2):
        self.max_iterations = max_iterations

    def run_with_self_healing(self, task_name: str, code_snippet: str, execution_env: dict) -> Any:
        current_code = code_snippet

        for iteration in range(1, self.max_iterations + 1):
            logger.info(f"[Agent] Executing '{task_name}' (Attempt {iteration}/{self.max_iterations})...")
            try:
                # Sandbox execution of the dynamic code string
                local_namespace = {}
                exec(current_code, execution_env, local_namespace)
                logger.info(f"[Agent] Task '{task_name}' completed successfully.")
                return local_namespace

            except Exception as e:
                error_msg = traceback.format_exc()
                logger.error(f"[Agent] Runtime failure caught:\n{error_msg}")

                if iteration >= self.max_iterations:
                    raise RuntimeError(f"Self-healing exhausted for '{task_name}' after {iteration} attempts.") from e

                logger.info("[Agent] Requesting contextual patch from local Ollama model...")
                current_code = self._fetch_llm_patch(current_code, error_msg)

    def _fetch_llm_patch(self, failing_code: str, error_trace: str) -> str:
        prompt = f"""You are an expert Python data engineer. The following Python code failed with an exception. Fix the code and return ONLY valid Python code inside standard markdown code blocks without markdown wrapper text.

Failing Code:
{failing_code}

Error Traceback:
{error_trace}
"""
        payload = {
            "model": MODEL_NAME,
            "prompt": prompt,
            "stream": False
        }

        try:
            response = requests.post(HAProxy_OLLAMA_URL, json=payload, timeout=30)
            response.raise_for_status()
            result = response.json().get("response", "")

            # Extract python code block if wrapped
            if "```python" in result:
                result = result.split("```python")[1].split("```")[0].strip()
            elif "```" in result:
                result = result.split("```")[1].split("```")[0].strip()

            logger.info("[Agent] Successfully received and parsed code patch from local LLM.")
            return result
        except Exception as api_err:
            logger.error(f"[Agent] Failed to fetch LLM patch from local gateway: {api_err}")
            raise api_err

if __name__ == "__main__":
    agent = ClosedLoopAgent()
    print("ClosedLoopAgent initialized.")
