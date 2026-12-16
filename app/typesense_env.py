from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse


def resolve_repo_root() -> Path:
    here = Path(__file__).resolve()
    for p in (
        here.parent,
        here.parent.parent,
        Path("/home/sam_workstation/km_lexicon"),
    ):
        if (p / ".env").is_file() or (p / "docker-compose.yml").is_file():
            return p
    return Path("/home/sam_workstation/km_lexicon")


ROOT_DIR = resolve_repo_root()
ENV_FILE = ROOT_DIR / ".env"


def read_dotenv(env_path: Path = ENV_FILE) -> dict[str, str]:
    data: dict[str, str] = {}
    if not env_path.is_file():
        return data
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        k, v = line.split("=", 1)
        v = v.strip().rstrip("\r")
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
            v = v[1:-1]
        data[k.strip()] = v
    return data


def get_typesense_config(env_path: Path = ENV_FILE) -> dict[str, object]:
    file_vars = read_dotenv(env_path)

    def pick(key: str, default: str = "") -> str:
        return (file_vars.get(key) or os.getenv(key) or default).strip().rstrip("\r")

    api_key = pick("TYPESENSE_API_KEY")
    if not api_key:
        raise RuntimeError(f"TYPESENSE_API_KEY missing in {env_path} and environment.")

    raw_url = pick("TYPESENSE_URL")
    if raw_url:
        parsed = urlparse(raw_url if "://" in raw_url else f"http://{raw_url}")
        protocol = (parsed.scheme or "http").strip()
        host = (parsed.hostname or "127.0.0.1").strip()
        port = parsed.port or (443 if protocol == "https" else 8108)
    else:
        protocol = pick("TYPESENSE_PROTOCOL", "http")
        host = pick("TYPESENSE_HOST", "127.0.0.1")
        try:
            port = int(pick("TYPESENSE_PORT", "8108"))
        except ValueError:
            port = 8108

    try:
        timeout = max(1.0, float(pick("TYPESENSE_TIMEOUT", "10")))
    except ValueError:
        timeout = 10.0

    collection = pick("TYPESENSE_COLLECTION", "omnisense_lexicon")
    base_url = f"{protocol}://{host}:{port}"
    return {
        "protocol": protocol,
        "host": host,
        "port": port,
        "api_key": api_key,
        "timeout": timeout,
        "collection": collection,
        "url": base_url,
    }
