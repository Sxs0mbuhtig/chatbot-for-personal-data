from __future__ import annotations

import gc
import logging
import sqlite3
import time
from collections.abc import Callable
from typing import Any

logger = logging.getLogger("km_lexicon.closed_loop_debugger")

DlqHandlerFn = Callable[[tuple[Any, ...], dict[str, Any], Exception], Any]


class PipelineExecutionError(Exception):
    """Custom exception wrapper for pipeline runtime failures."""


class ClosedLoopDebugger:
    """Handles log-driven troubleshooting, exception classification, and retry recovery."""

    def __init__(
        self,
        max_retries: int = 3,
        backoff_factor: float = 1.5,
        *,
        initial_backoff_s: float = 1.0,
        max_backoff_s: float = 30.0,
        dlq_handler: DlqHandlerFn | None = None,
    ) -> None:
        if max_retries < 1:
            msg = "max_retries must be at least 1"
            raise ValueError(msg)
        if backoff_factor < 1.0:
            msg = "backoff_factor must be at least 1.0"
            raise ValueError(msg)
        if initial_backoff_s < 0 or max_backoff_s < 0:
            msg = "backoff durations must be non-negative"
            raise ValueError(msg)

        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.initial_backoff_s = initial_backoff_s
        self.max_backoff_s = max_backoff_s
        self.dlq_handler = dlq_handler

    def execute_with_healing(
        self,
        operation: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """Executes a target function with error interception and adaptive retry recovery."""
        attempt = 0
        current_backoff = min(self.initial_backoff_s, self.max_backoff_s)

        while attempt < self.max_retries:
            attempt += 1
            try:
                logger.info(
                    "[Debugger] Execution attempt %d/%d...",
                    attempt,
                    self.max_retries,
                )
                return operation(*args, **kwargs)

            except sqlite3.IntegrityError as err:
                logger.error(
                    "[Debugger] Constraint Violation caught: %s. Routing payload to DLQ.",
                    err,
                )
                self._handle_dlq_fallback(args, kwargs, err)
                break

            except (sqlite3.OperationalError, TimeoutError) as err:
                logger.warning(
                    "[Debugger] Operational/Lock Error caught: %s. Retrying after %.2fs...",
                    err,
                    current_backoff,
                )
                if attempt < self.max_retries and current_backoff > 0:
                    time.sleep(current_backoff)
                    current_backoff = min(
                        current_backoff * self.backoff_factor,
                        self.max_backoff_s,
                    )

            except MemoryError as err:
                logger.critical(
                    "[Debugger] Out-Of-Memory (OOM) exception caught: %s. "
                    "Forcing GC and throttling before retry.",
                    err,
                )
                self._throttle_resources()
                if attempt < self.max_retries and current_backoff > 0:
                    time.sleep(current_backoff)
                    current_backoff = min(
                        current_backoff * self.backoff_factor,
                        self.max_backoff_s,
                    )

            except (OSError, RuntimeError, ValueError, TypeError) as err:
                logger.error(
                    "[Debugger] Exception on attempt %d: %s - %s",
                    attempt,
                    type(err).__name__,
                    err,
                )
                if attempt >= self.max_retries:
                    msg = f"Pipeline failed permanently after {attempt} attempts: {err}"
                    raise PipelineExecutionError(msg) from err
                if current_backoff > 0:
                    time.sleep(current_backoff)
                    current_backoff = min(
                        current_backoff * self.backoff_factor,
                        self.max_backoff_s,
                    )

        return None

    def _handle_dlq_fallback(
        self,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        error: Exception,
    ) -> None:
        """Quarantines failing records to prevent cascading pipeline crashes."""
        if self.dlq_handler is not None:
            self.dlq_handler(args, kwargs, error)
        logger.info(
            "[DLQ Manager] Quarantined transaction payload due to: %s",
            error,
        )

    def _throttle_resources(self) -> None:
        """Performs emergency resource cleanup."""
        collected = gc.collect()
        logger.info(
            "[Resource Manager] Garbage collection forced following OOM (%d objects freed).",
            collected,
        )


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    debugger = ClosedLoopDebugger()
    logger.info(
        "ClosedLoopDebugger initialized (max_retries=%d, backoff_factor=%.2f).",
        debugger.max_retries,
        debugger.backoff_factor,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
