# km_lexicon — Lexicon Query Platform, Guarded Pipeline & Phase 4.2 Ecosystem

## 1. Ecosystem Overview & Multi-Phase Evolution
`km_lexicon` provides a guarded lexical query platform and cross-regional lexicon service built on Python 3.12, SQLite, Pytest, JSON audit logging, socket probes, an OpenAPI contract, and mirrored Python and JavaScript SDKs. Across its phases, the platform has evolved from internal query hardening into a public-facing developer and academic portal supporting regional language and cognate lookups while enforcing strict pre-storage checks.

### Phase Progression at a Glance
- **Foundational & Guarded Query Pipeline (Phase 4.1 Hardening):** Focused on internal hardening around `moderate.py` and `inspect_query_with_log`, including upstream HAProxy gateway socket checks (`127.0.0.1:11435`), fail-closed fallback states, input validation bounds, outer whitespace trimming, structured JSON audit logging, and passing `decision.sanitized_query` only when allowed before touching SQLite storage.
- **Cross-Regional Harmonization & Public API Platform (Phase 4.2):** Expands `km_lexicon` into a public developer and academic portal featuring a rate-limited OpenAPI query endpoint, unified response contracts across permitted, guard-refused, and rate-limited outcomes, nested regional and cognate data inside permitted entries, language-agnostic shared JSON fixtures, mirrored Python and JavaScript SDKs, and linked portal documentation.

---

## 2. End-to-End Request & Guarded Architecture Flow
Every incoming query follows a strict pre-storage execution order so invalid, unsafe, or over-limit requests never hit the SQLite database:

1. **Rate Limiter First:** Requests pass through rate-limiting before query inspection or storage access.
2. **Guard Inspection (`inspect_query_with_log` & `moderate.py`):** Allowed rate-limit requests enter `inspect_query_with_log`, which verifies upstream HAProxy gateway availability (`127.0.0.1:11435`), handles fail-closed fallback states, validates input bounds, trims outer whitespace, and records structured JSON audit logs.
3. **Storage Access With `decision.sanitized_query`:** Only permitted decisions proceed to SQLite storage lookups, using `decision.sanitized_query` rather than raw untrimmed input.

---

## 3. Unified Response Contract & Outcome Blocks
Both the OpenAPI specification and the Python and JavaScript SDKs return a unified response shape across three primary outcomes:

- **Shared Top-Level Envelope:** Carries common response metadata including outcome status and `reason`.
- **Permitted Outcome Block:** Includes `sanitized_query` and matching lexicon entries. Each entry nests regional language and cognate items with core minimal fields:
  - **Language code**
  - **Related form**
  - **Relation / cognate note**
  - Supports both populated regional/cognate collections and empty regional/cognate collections (`[]`) on standalone entries.
- **Guard-Refused Outcome Block:** Represents requests blocked by `inspect_query_with_log` / `moderate.py` (such as validation bounds, gateway/fallback states, or guard policy refusals) with an explicit `reason` code.
- **Rate-Limited Outcome Block:** Represents requests throttled by the rate limiter prior to inspection or storage access with an explicit `reason` code.

---

## 4. OpenAPI Contract & Shared JSON Fixtures
- **Outcome-Grouped Schema Design:** Keeps shared envelope fields in a common base structure and separates permitted (`sanitized_query`, entries, nested regional/cognate items), guard-refused, and rate-limited fields into distinct outcome blocks.
- **Shared Fixture Filenames:** Every shared JSON fixture file starts with its outcome prefix (`permitted`, `guard-refused`, or `rate-limited`) followed by a concise scenario descriptor so fixtures remain self-documenting across OpenAPI validation, Python `pytest` suites, and JavaScript test suites.

---

## 5. Mirrored Python & JavaScript SDKs and Quickstarts
- **Quickstart Parity:** Both Python and JavaScript quickstart examples check the same top-level permitted fields (`outcome`, `reason`, `sanitized_query`, and entries) and iterate through each entry's nested regional/cognate items using the same minimal fields (language code, related form, and relation/cognate note) in the same order.
- **Mirrored SDK Reference Pages:** Both SDK reference pages follow the same section order—client initialization, the guarded query method, unified response fields across permitted, guard-refused, and rate-limited outcomes, and permitted entry plus nested regional/cognate item fields—linked back to the quickstart.
- **Reason Code Cross-Referencing:** Both SDK reference pages link their response `reason` documentation directly to the central outcome-grouped reason code reference rather than duplicating full reason code tables inside each SDK reference.

---

## 6. Developer Portal Navigation & Reason Code Index
- **Connected Portal Flow:** Links the quickstart into the mirrored Python and JavaScript SDK reference pages, and links from SDK response `reason` documentation and outcome sections into the central reason code reference.
- **Outcome-Grouped Reason Codes:** Groups reason codes into permitted, guard-refused, and rate-limited sections, documenting each code's exact string value, outcome category, triggering condition, and recommended caller action.

---

## 7. Testing Strategy & Final Phase 4.2 Readiness Check
- **Isolated Cognate & Empty-List Tests:** Verify permitted responses and shared fixtures for entries with populated nested regional/cognate items (checking language code, related form, and relation/cognate note) as well as entries with empty regional/cognate lists alongside permitted status and `sanitized_query`.
- **Unified Cross-Layer Readiness Pass:** Before release, verify all outcome paths—permitted responses with populated or empty regional/cognate lists, `sanitized_query` propagation, guard refusals, and rate-limit blocks—consistently across the OpenAPI schema, shared fixtures, Python and JavaScript SDKs, portal documentation, and automated tests.

---

## 8. Ecosystem Document Chain
- **Master Hub & Area READMEs:** Chain and cross-link the portal/quickstart guide, Python/JavaScript SDKs guide, OpenAPI contract/shared fixtures guide, and tests/readiness guide around this shared contract so every directory and documentation surface stays synchronized as `km_lexicon` evolves.
