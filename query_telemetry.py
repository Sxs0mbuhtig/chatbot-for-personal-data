import json
import os
from datetime import datetime, timezone

from shared_lexicon_helpers import hash_user_ip as _canon_hash_user_ip

TELEMETRY_FILE = "query_telemetry.json"
UNMATCHED_FILE = "unmatched_queries.json"


def hash_user_ip(*args, **kwargs):
    return _canon_hash_user_ip(*args, **kwargs)


def _load_json(filepath):
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError, ValueError):
            return {}
    return {}


def _save_json(filepath, data):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def log_query(query: str, ip: str, status: str = "exact_match", hits: int = 1):
    data = _load_json(TELEMETRY_FILE)
    hashed_ip = hash_user_ip(ip)
    if query not in data:
        data[query] = {"count": 0, "status": status, "last_searched": None, "ips": []}

    data[query]["count"] += 1
    data[query]["status"] = status
    data[query]["last_searched"] = datetime.now(timezone.utc).isoformat()
    if hashed_ip not in data[query]["ips"]:
        data[query]["ips"].append(hashed_ip)

    _save_json(TELEMETRY_FILE, data)


def log_unmatched_query(query: str, ip: str):
    log_query(query, ip, status="unmatched_queued", hits=0)

    unmatched = _load_json(UNMATCHED_FILE)
    if query not in unmatched:
        unmatched[query] = {
            "query": query,
            "count": 0,
            "first_logged": datetime.now(timezone.utc).isoformat(),
            "last_logged": None,
            "status": "pending_ai_review",
        }

    unmatched[query]["count"] += 1
    unmatched[query]["last_logged"] = datetime.now(timezone.utc).isoformat()
    _save_json(UNMATCHED_FILE, unmatched)
