#!/usr/bin/env python3
import sys
import argparse
import requests
import json
from pathlib import Path

HAProxy_OLLAMA_URL = "http://127.0.0.1:11435/api/generate"
DEFAULT_MODEL = "qwen2.5-coder:14b"

def generate_artifact(prompt: str, model: str = DEFAULT_MODEL) -> str:
    """Queries local Ollama via HAProxy gateway to draft ingestion scripts or dbt models."""
    system_prompt = (
        "You are an expert data engineering copilot for the km_lexicon project. "
        "Generate clean, production-grade Python scripts or dbt models based on user instructions. "
        "Return ONLY valid code inside markdown fences."
    )
    payload = {
        "model": model,
        "prompt": f"{system_prompt}\n\nUser Request: {prompt}",
        "stream": False
    }

    print(f"[Copilot] Connecting to local inference cluster ({model})...")
    try:
        response = requests.post(HAProxy_OLLAMA_URL, json=payload, timeout=60)
        response.raise_for_status()
        result = response.json().get("response", "")

        # Extract code block if wrapped
        if "```python" in result:
            result = result.split("```python")[1].split("```")[0].strip()
        elif "```sql" in result:
            result = result.split("```sql")[1].split("```")[0].strip()
        elif "```" in result:
            result = result.split("```")[1].split("```")[0].strip()

        return result
    except Exception as e:
        print(f"[Error] Failed to communicate with local LLM gateway: {e}")
        sys.exit(1)

def main():
    parser = argparse.ArgumentParser(description="km_lexicon Data Engineering Copilot CLI")
    parser.add_argument("prompt", type=str, help="Natural language instruction for script or dbt model generation")
    parser.add_argument("--output", type=str, required=True, help="Destination filepath to save the reviewed artifact")
    parser.add_argument("--model", type=str, default=DEFAULT_MODEL, help="Local Ollama model to use")
    args = parser.parse_args()

    print(f"[Copilot] Processing request: '{args.prompt}'")
    code_artifact = generate_artifact(args.prompt, args.model)

    print("\n--- [Generated Artifact Preview for Review] ---")
    print(code_artifact)
    print("-----------------------------------------------\n")

    choice = input("Do you want to accept and save this artifact? [y/N]: ").strip().lower()
    if choice == 'y':
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, mkdirs=True, exist_ok=True)
        out_path.write_text(code_artifact)
        print(f"[Success] Artifact successfully saved to '{out_path}'")
    else:
        print("[Abort] Artifact discarded by human operator.")

if __name__ == "__main__":
    main()
