from app.corpus.data_validation_gate_engine import DataValidationGate

gate = DataValidationGate()
bad_records = [
    {"url": "", "sanitized_text": ""},
    {"english_anchor": "computer", "kh_lemma": "កុំព្យូទ័រ"},
]
filtered = gate.validate_batch_records(bad_records)
assert len(filtered) == 1  # Malformed record dropped, valid retained
