from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("km_lexicon.validation_gate")


def _has_non_empty_str(value: Any) -> bool:
    """Returns True if `value` is a non-whitespace string."""
    return isinstance(value, str) and bool(value.strip())


class DataValidationGate:
    """Enforces data quality contracts, dynamic schema validation, and record filtering."""

    def __init__(self, expected_min_tables: int = 1) -> None:
        if expected_min_tables < 0:
            msg = "expected_min_tables must be non-negative"
            raise ValueError(msg)
        self.expected_min_tables = expected_min_tables

    def validate_profile(self, profile_state: dict[str, Any]) -> bool:
        """Dynamically inspects the database profile without hardcoding strict table names."""
        if not isinstance(profile_state, dict) or not profile_state:
            logger.error(
                "[Validation Gate] Critical Error: Invalid or empty profile state."
            )
            return False

        table_count = len(profile_state)
        if table_count < self.expected_min_tables:
            logger.error(
                "[Validation Gate] Critical Error: Found %d tables, expected at least %d.",
                table_count,
                self.expected_min_tables,
            )
            return False

        for table, meta in profile_state.items():
            if not isinstance(meta, dict):
                logger.error(
                    "[Validation Gate] Critical Error: Malformed metadata for table '%s'.",
                    table,
                )
                return False

            row_count = meta.get("row_count", -1)
            if (
                isinstance(row_count, bool)
                or not isinstance(row_count, (int, float))
                or row_count < 0
            ):
                logger.error(
                    "[Validation Gate] Critical Error: Invalid row count (%r) for table '%s'.",
                    row_count,
                    table,
                )
                return False

        logger.info(
            "[Validation Gate] Dynamic schema profile validation passed across %d tables.",
            table_count,
        )
        return True

    def validate_batch_records(
        self,
        records: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Filters out malformed or poisoned records before execution."""
        if not isinstance(records, list):
            msg = "records must be a list of dictionaries"
            raise TypeError(msg)

        valid_records: list[dict[str, Any]] = []
        dropped_count = 0

        for idx, record in enumerate(records):
            if not isinstance(record, dict):
                dropped_count += 1
                logger.warning(
                    "[Validation Gate] Dropping record index %d: Record is not a mapping.",
                    idx,
                )
                continue

            has_anchor = _has_non_empty_str(record.get("english_anchor"))
            has_url = _has_non_empty_str(record.get("url"))
            if not has_anchor and not has_url:
                dropped_count += 1
                logger.warning(
                    "[Validation Gate] Dropping record index %d: Missing mandatory identifiers.",
                    idx,
                )
                continue

            valid_records.append(record)

        logger.info(
            "[Validation Gate] Validated %d out of %d records (dropped=%d).",
            len(valid_records),
            len(records),
            dropped_count,
        )
        return valid_records


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    gate = DataValidationGate()
    logger.info(
        "DataValidationGate initialized with dynamic inspection (min_tables=%d).",
        gate.expected_min_tables,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
