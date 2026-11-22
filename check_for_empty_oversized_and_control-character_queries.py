import json
import socket
import tempfile

from moderate import inspect_query_with_log


def run_bad_query_shapes_sandbox_test() -> dict[str, bool]:
    """Verify empty, oversized, and control-character queries fail closed with matching logs."""
    with tempfile.TemporaryDirectory():
        captured: list[str] = []

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            open_port = server.getsockname()[1]

            empty_decision = inspect_query_with_log(
                "   ",
                log_sink=captured.append,
                host="127.0.0.1",
                port=open_port,
                timeout=0.2,
                max_length=128,
            )
            empty_log = json.loads(captured[-1])

            oversized_decision = inspect_query_with_log(
                "ក" * 129,
                log_sink=captured.append,
                host="127.0.0.1",
                port=open_port,
                timeout=0.2,
                max_length=128,
            )
            oversized_log = json.loads(captured[-1])

            ctrl_decision = inspect_query_with_log(
                "កុមព្យូទ័រ\x00",
                log_sink=captured.append,
                host="127.0.0.1",
                port=open_port,
                timeout=0.2,
                max_length=128,
            )
            ctrl_log = json.loads(captured[-1])

        return {
            "empty_query_rejected_and_logged": (
                not empty_decision.allowed
                and empty_decision.reason == "empty_query"
                and empty_log["outcome"] == "fail_closed"
                and empty_log["reason"] == "empty_query"
            ),
            "oversized_query_rejected_and_logged": (
                not oversized_decision.allowed
                and oversized_decision.reason == "query_exceeds_max_length"
                and oversized_log["outcome"] == "fail_closed"
                and oversized_log["reason"] == "query_exceeds_max_length"
            ),
            "control_char_query_rejected_and_logged": (
                not ctrl_decision.allowed
                and ctrl_decision.reason == "control_character_rejected"
                and ctrl_log["outcome"] == "fail_closed"
                and ctrl_log["reason"] == "control_character_rejected"
            ),
        }


if __name__ == "__main__":
    print(run_bad_query_shapes_sandbox_test())
