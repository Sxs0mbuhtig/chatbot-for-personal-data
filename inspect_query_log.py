import json
from pathlib import Path
import socket
import tempfile

from moderate import inspect_query_with_log


def run_logged_guard_sandbox_test() -> dict[str, bool]:
    """Verify ModerationDecision and parsed JSON log together in a temporary sandbox."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        log_file = Path(tmp_dir) / "guard_events.jsonl"
        captured: list[str] = []

        def record_log(line: str) -> None:
            captured.append(line)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

        # 1. Fail-closed check when gateway port is closed in sandbox
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            closed_port = sock.getsockname()[1]

        blocked_decision = inspect_query_with_log(
            "  កុមព្យូទ័រ  ",
            log_sink=record_log,
            host="127.0.0.1",
            port=closed_port,
            timeout=0.1,
        )
        blocked_entry = json.loads(captured[-1])

        # 2. Allowed check when an ephemeral local listener accepts connections
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            open_port = server.getsockname()[1]

            allowed_decision = inspect_query_with_log(
                "  កុមព្យូទ័រ  ",
                log_sink=record_log,
                host="127.0.0.1",
                port=open_port,
                timeout=0.2,
            )
            allowed_entry = json.loads(captured[-1])

        return {
            "fail_closed_decision_and_log_match": (
                not blocked_decision.allowed
                and blocked_entry["outcome"] == "fail_closed"
                and blocked_entry["reason"] == blocked_decision.reason
            ),
            "allowed_decision_and_log_match": (
                allowed_decision.allowed
                and allowed_decision.sanitized_query == "កុមព្យូទ័រ"
                and allowed_entry["outcome"] == "allowed"
                and allowed_entry["reason"] == allowed_decision.reason
                and allowed_entry["has_sanitized_query"] is True
            ),
            "sandbox_log_file_written": log_file.exists() and len(captured) == 2,
        }


if __name__ == "__main__":
    print(run_logged_guard_sandbox_test())
