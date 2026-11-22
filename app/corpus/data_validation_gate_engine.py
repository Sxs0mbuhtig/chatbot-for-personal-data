#!/usr/bin/env python3
import logging
from typing import Dict, Any, List

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.validation_gate")

class DataValidationGate:
    """Enforces data quality contracts, dynamic schema validation, and record filtering before execution."""

    def __init__(self, expected_min_tables: int = 1):
        self.expected_min_tables = expected_min_tables

    def validate_profile(self, profile_state: Dict[str, Any]) -> bool:
        """Dynamically inspects the database profile without hardcoding strict table names."""
        if not profile_state or not isinstance(profile_state, dict):
            logger.error("[Validation Gate] Critical Error: Invalid or empty profile state.")
            return False

        if len(profile_state) < self.expected_min_tables:
            logger.error(f"[Validation Gate] Critical Error: Found {len(profile_state)} tables, expected at least {self.expected_min_tables}.")
            return False

        for table, meta in profile_state.items():
            row_count = meta.get("row_count", -1)
            if row_count < 0:
                logger.error(f"[Validation Gate] Critical Error: Invalid row count ({row_count}) for table '{table}'.")
                return False

        logger.info(f"[Validation Gate] Dynamic schema profile validation passed across {len(profile_state)} tables.")
        return True

    def validate_batch_records(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Filters out malformed or poisoned records before execution."""
        valid_records = []
        for idx, record in enumerate(records):
            if not record.get("english_anchor") and not record.get("url"):
                logger.warning(f"[Validation Gate] Dropping record index {idx}: Missing mandatory identifiers.")
                continue
            valid_records.append(record)

        logger.info(f"[Validation Gate] Validated {len(valid_records)} out of {len(records)} records.")
        return valid_records

if __name__ == "__main__":
    gate = DataValidationGate()
    print("DataValidationGate initialized with dynamic inspection.")
