import socket


def is_gateway_reachable(
    host: str = "127.0.0.1", port: int = 11435, timeout: float = 0.5
) -> bool:
    """Return True if a TCP connection to the gateway succeeds within timeout seconds."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def evaluate_gateway_route(
    host: str = "127.0.0.1", port: int = 11435, timeout: float = 0.5
) -> dict[str, object]:
    """Select gateway path when reachable or fall back deterministically to local-only mode."""
    reachable = is_gateway_reachable(host=host, port=port, timeout=timeout)
    return {
        "gateway_reachable": reachable,
        "execution_mode": "gateway" if reachable else "local_fallback",
    }


if __name__ == "__main__":
    print(evaluate_gateway_route())
