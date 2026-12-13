# BloodDB Normative Semantics Specification

**Version:** 0.1 (Normative for Reference Oracle `reference/model.py` and P0 Blood CLI)  
**Date:** 2026-12-13  

All implementations of BloodDB — both the Python behavioral oracle (`reference/model.py`) and the future Blood binary — MUST conform identically to this specification and pass `reference/conformance.py`.

---

## 1. Data Model & Validation Limits

### 1.1. Document ID (`id`)
- Must be a valid UTF-8 string.
- Length: **`1 <= len(id_utf8_bytes) <= 256`** (configurable ceiling in code, default 256 bytes).
- Must not contain NUL bytes (`\x00`), CR (`\r`), or LF (`\n`).
- Leading/trailing whitespace is preserved literally if present (no silent trimming), except empty string `""` is rejected (`ERR_INVALID_ID`).

### 1.2. Document Payload (`doc`)
- Must be valid UTF-8 JSON whose **top-level value is a JSON object** (`{ ... }`). Top-level arrays (`[]`), strings, numbers, booleans, and `null` are rejected (`ERR_INVALID_JSON`).
- **Default P0 safety bounds** (documented and overridable only via explicit config, never silently unbounded):
  - `MAX_DOC_BYTES = 16 MiB` (`16 * 1024 * 1024` bytes)
  - `MAX_JSON_DEPTH = 64` (nested objects/arrays beyond 64 levels are rejected with `ERR_LIMIT_EXCEEDED`)
- **Duplicate JSON object keys:** Strictly **rejected** (`ERR_DUPLICATE_KEY`) on `put` and `import` to avoid cross-parser ambiguity (e.g., first-wins vs last-wins differences between `jq`, Python `json`, SQLite, and Blood `std.json`).
  - *Stage B note:* If Blood's `std.json` does not natively detect duplicate keys, BloodDB's validator layer MUST enforce rejection before persisting.
- **Numeric precision:** JSON integers within signed 64-bit integer range (`[-2^63, 2^63 - 1]`) and IEEE-754 finite numbers (`NaN`/`Infinity` rejected as invalid JSON per RFC 8259) must round-trip without silent corruption. Because P0 stores the validated UTF-8 JSON payload bytes verbatim (or canonically normalized only when comparing outputs), raw stored payloads preserve exact numeric lexical representation.
- **Metadata separation:** Storage metadata (`id`, `rev`, `deleted`, `op`) is stored in structured record fields and envelope responses — BloodDB NEVER injects magic keys like `_rev` or `_id` into the user's JSON object.

### 1.3. Global Revisions
- Every mutating operation (`put`, `delete`, `restore`) appends a new record and assigns a **global, strictly monotonic, 1-based unsigned 64-bit integer revision**: `1, 2, 3, ...`.
- An empty newly initialized database has `latest_rev = 0`.
- Revisions are **authoritative logical order** in P0 (independent of wall-clock skew).
- Historical records are **immutable**: neither `put`, `delete`, nor `restore` modifies or removes prior records.

---

## 2. Operation Semantics

| Operation | Arguments | Success Behavior & Return Payload | Error Cases |
|---|---|---|---|
| `init` | `<db_path>` | Creates a new empty `.bdb` file (`latest_rev = 0`). Fails if file already exists (`ERR_ALREADY_EXISTS`) unless `--force` is explicitly not used in P0 (P0 refuses overwrite). | `ERR_ALREADY_EXISTS`, `ERR_IO` |
| `put` | `<db_path> <id> <json_obj>` | Validates `id` and `json_obj`. Appends `PUT` record at `rev = global_rev + 1` linking to prior offset of `id` (or `0`). Returns `{ "id", "rev", "op": "put" }`. Allowed whether `id` is new, live, or previously tombstoned (revives ID with new revision). | `ERR_INVALID_ID`, `ERR_INVALID_JSON`, `ERR_DUPLICATE_KEY`, `ERR_LIMIT_EXCEEDED`, `ERR_CORRUPT`, `ERR_IO` |
| `get` | `<db_path> <id>` | Returns latest live revision of `id`: `{ "id", "rev", "doc": <json_obj> }`. If `id` has never existed OR its latest record is a `TOMBSTONE`, fails with `ERR_NOT_FOUND`. | `ERR_INVALID_ID`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `get --rev` | `<db_path> <id> --rev <R>` | `R` must be integer `>= 1`. If `R > db.latest_rev`, fails with `ERR_REV_OUT_OF_RANGE`. Otherwise resolves the **latest record for `id` with `record.rev <= R`**. If that record is `PUT`, returns `{ "id", "rev": record.rev, "requested_rev": R, "doc": <json_obj> }`. If no record for `id` exists at `<= R` OR the resolved record is `TOMBSTONE`, fails with `ERR_NOT_FOUND`. | `ERR_INVALID_ID`, `ERR_INVALID_ARG`, `ERR_REV_OUT_OF_RANGE`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `history` | `<db_path> <id>` | Returns all records ever written for `id` in **ascending revision order** (oldest → newest), including `TOMBSTONE` entries: `{ "id", "revisions": [ { "rev", "op": "put"\|"delete", "doc": <obj\|null> }, ... ] }`. If `id` has never existed in the DB, fails with `ERR_NOT_FOUND`. (If `id` existed and was deleted, `history` STILL succeeds and shows the full timeline including the delete tombstone!) | `ERR_INVALID_ID`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `delete` | `<db_path> <id>` | **Explicit missing/already-deleted policy:** If `id` has never existed OR is already tombstoned (not currently live), fails with `ERR_NOT_FOUND` (prevents silent typo deletes and redundant tombstone spam). If currently live, appends a `TOMBSTONE` record at `rev = global_rev + 1` and returns `{ "id", "rev", "op": "delete" }`. | `ERR_INVALID_ID`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `restore` | `<db_path> <id> --rev <R>` | `R` must be integer `>= 1` and `<= db.latest_rev` (else `ERR_REV_OUT_OF_RANGE`). Resolves the state of `id` at revision `R` (using exact `get --rev R` resolution rules). If `id` was absent or tombstoned at `R`, fails with `ERR_NOT_FOUND` (cannot restore a deleted/non-existent state; use `delete` for that). Otherwise appends a **new `PUT` record** at `new_rev = global_rev + 1` containing the exact JSON payload from the resolved revision, leaving all intermediate revisions untouched. Returns `{ "id", "rev": new_rev, "restored_from_rev": resolved.rev, "op": "restore" }`. Works even if `id` is currently tombstoned! | `ERR_INVALID_ID`, `ERR_INVALID_ARG`, `ERR_REV_OUT_OF_RANGE`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `import` | `<db_path> <jsonl_path> --id-field <field>` | Reads JSONL line-by-line (blank lines skipped). Each non-empty line must be a valid JSON object containing string field `<field>` satisfying ID rules. Appends each record via `put(id, obj)` in input order. Re-importing an existing ID creates a new revision (preserving prior value in history). In P0, commit granularity is per-record: if line `K` fails validation, import stops immediately, reports exact `imported_count` (valid prefix `0..K-1`) and failing line number on stderr, and exits non-zero. | `ERR_INVALID_JSON`, `ERR_INVALID_ID`, `ERR_DUPLICATE_KEY`, `ERR_LIMIT_EXCEEDED`, `ERR_IO` |
| `export` | `<db_path> --format jsonl [--all-revisions]` | Default (current live state): emits one compact JSON line per live (non-tombstoned) document sorted deterministically by `id` (UTF-8 lexicographical byte order): `{"id":"...","rev":N,"doc":{...}}`. With `--all-revisions`: emits every record in global revision order `1..latest_rev` including tombstones (`"doc":null` for deletes). | `ERR_CORRUPT`, `ERR_IO` |

---

## 3. CLI I/O & Exit Code Contract

- **stdout:** Strictly machine-readable JSON (single JSON object per command, or JSONL for `export`). Never mix banners, spinners, or warnings into stdout.
- **stderr:** Human-readable or structured JSON diagnostics (`{"error":{"code":"ERR_...","message":"..."}}`). Error messages MUST NOT dump full user document payloads (prevents accidental secret leakage into terminal logs).
- **Stable Exit Codes:**

| Exit Code | Error Code(s) | Meaning |
|---:|---|---|
| `0` | — | Success |
| `1` | `ERR_IO`, `ERR_INTERNAL` | Unexpected I/O or runtime failure |
| `2` | `ERR_INVALID_ARG`, `ERR_INVALID_ID`, `ERR_INVALID_JSON`, `ERR_DUPLICATE_KEY`, `ERR_LIMIT_EXCEEDED`, `ERR_ALREADY_EXISTS` | Caller/input validation error |
| `3` | `ERR_NOT_FOUND`, `ERR_REV_OUT_OF_RANGE` | Missing document or invalid revision target |
| `4` | `ERR_CORRUPT`, `ERR_UNSUPPORTED_VERSION`, `ERR_TORN_TAIL` | Storage integrity / format error |

---

## 4. Core Invariants (Verified by Property Tests)

1. **Monotonicity:** Every successful `put`, `delete`, or `restore` strictly increases `db.latest_rev` by exactly `1`.
2. **History Immutability:** For any `id` and any `R <= db.latest_rev`, once `get(id, R)` produces a result (or `NOT_FOUND`), no future `put`, `delete`, or `restore` on any ID can ever change the result of `get(id, R)`.
3. **Restore Soundness:** After `restore(id, R)` succeeds with `new_rev`, `get(id).doc == get(id, R).doc`, and `len(history(id))` increases by `1`.
4. **Tombstone Fidelity:** After `delete(id)` succeeds at `rev_d`, `get(id)` returns `ERR_NOT_FOUND`, `get(id, rev_d)` returns `ERR_NOT_FOUND`, `get(id, rev_d - 1)` still returns the prior live value, and `history(id)` ends with `{rev: rev_d, op: "delete", doc: null}`.
5. **Reopen Determinism:** Closing and reopening a database file produces an identical primary index and identical answers for all `get`, `get --rev`, `history`, and `export` queries.
