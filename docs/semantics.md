# BloodDB Normative Semantics Specification

**v0.1 CLI and Python oracle** · 2026-12-23

The [native CLI](../src/main.blood) and the [behavioral oracle](../reference/model.py) share the operation contract below. The oracle models logical state. Files, locking, sync and recovery are exercised against the compiled executable.

The optional global flag `--durability durable|buffered` precedes the command. The default is `durable`. See the [failure policy](durability.md) for per-record sync and ambiguous write errors.

---

## 1. Data Model & Validation Limits

### 1.1. Document ID (`id`)
- Must be a valid UTF-8 string (no unpaired UTF-16 surrogate codepoints).
- Length: **`1 <= len(id_utf8_bytes) <= 256`**.
- Must not contain NUL (`\x00`), CR (`\r`), or LF (`\n`).
- Leading/trailing spaces are preserved literally (no silent trimming); empty string `""` is rejected (`ERR_INVALID_ID`).

### 1.2. Document Payload (`doc`)
- Must be valid UTF-8 JSON (strict RFC 8259, no unpaired surrogates like `\ud800` without valid low surrogate) whose **top-level value is a JSON object** (`{ ... }`). Top-level arrays, strings, numbers, booleans, and `null` are rejected (`ERR_INVALID_JSON`).
- **Default P0 safety bounds** (measured on the **raw input UTF-8 payload bytes** before parsing, never after re-serialization):
  - `MAX_DOC_BYTES = 16 MiB` (`16 * 1024 * 1024` bytes)
  - `MAX_JSON_DEPTH = 64` (nested objects/arrays beyond 64 levels rejected cleanly with `ERR_LIMIT_EXCEEDED`, never crashing with stack overflow / `RecursionError`)
  - `MAX_NUMBER_CHARS = 128` (prevents giant-digit DoS payloads like 5,000-digit integers; rejected cleanly with `ERR_LIMIT_EXCEEDED`)
- **Duplicate JSON object keys:** Strictly **rejected** (`ERR_DUPLICATE_KEY`), including escaped equivalents (`"x"` and `"\u0078"`).
- **Numeric fidelity & strict finite bounds:**
  - `NaN`, `Infinity`, `-Infinity` are rejected (`ERR_INVALID_JSON`).
  - Floating-point literals that overflow IEEE-754 finite double range (e.g. `1e400` → `Infinity`) or non-zero literals that underflow silently to `0.0` (e.g. `1e-400`) are rejected (`ERR_INVALID_JSON`) so an accepted document can NEVER fail on `export` or silently mutate to zero!
  - Integers outside signed 64-bit range (`[-2^63, 2^63 - 1]`) are rejected (`ERR_INVALID_JSON`) in P0 so cross-language parity (Blood `i64` / Python / JSON consumers) is unambiguous.
  - **Verbatim payload preservation:** Storage (and the behavioral oracle) retains the exact validated UTF-8 JSON payload bytes so `get` and `restore` preserve exact original lexical representation (e.g. `1.2300`, `-0`, key order) without lossy re-serialization.
- **Metadata separation:** Storage metadata (`id`, `rev`, `op`) lives in framing/envelopes; BloodDB NEVER injects magic keys into the user's JSON object.

### 1.3. Global Revisions
- Every mutating operation (`put`, `delete`, `restore`) appends one record and assigns a **global, strictly monotonic, 1-based unsigned 64-bit integer revision**: `1, 2, 3, ...`.
- Empty newly initialized DB has `latest_rev = 0`.
- Historical records are **immutable**.

---

## 2. Operation Semantics (P0)

| Operation | CLI Syntax | Success Behavior & Return JSON | Error Cases |
|---|---|---|---|
| `init` | `blooddb init <db>` | Creates a new empty `.bdb` file (`latest_rev = 0`, random `database_uuid`). Refuses to overwrite existing file (`ERR_ALREADY_EXISTS`). | `ERR_ALREADY_EXISTS`, `ERR_IO` |
| `put` | `blooddb put <db> <id> (<json> \| --stdin \| --file <path>)` | Validates `id` and raw UTF-8 JSON object bytes (`--stdin` / `--file` required for docs exceeding OS `ARG_MAX`, e.g. >1 MiB on macOS). Appends `PUT` record at `rev = latest_rev + 1`. Returns `{"id","rev","op":"put"}`. | `ERR_INVALID_ID`, `ERR_INVALID_JSON`, `ERR_DUPLICATE_KEY`, `ERR_LIMIT_EXCEEDED`, `ERR_CORRUPT`, `ERR_TORN_TAIL`, `ERR_IO` |
| `get` | `blooddb get <db> <id>` | Returns latest live revision: `{"id","rev","doc":<raw_json_obj>}`. Fails with `ERR_NOT_FOUND` if missing or tombstoned. | `ERR_INVALID_ID`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `get --rev` | `blooddb get <db> <id> --rev <R>` | `R` must be integer `>= 1` (else `ERR_INVALID_ARG`). If `R > latest_rev`, fails with `ERR_REV_OUT_OF_RANGE`. Resolves latest record of `id` with `record.rev <= R`; returns `{"id","rev","requested_rev":R,"doc":<obj>}` if `PUT`, else `ERR_NOT_FOUND`. | `ERR_INVALID_ID`, `ERR_INVALID_ARG`, `ERR_REV_OUT_OF_RANGE`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `history` | `blooddb history <db> <id>` | Returns all records for `id` in ascending revision order, including tombstones: `{"id","revisions":[{"rev","op":"put"\|"delete","doc":<obj\|null>},...]}`. Fails with `ERR_NOT_FOUND` only if `id` has never existed. | `ERR_INVALID_ID`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_IO` |
| `delete` | `blooddb delete <db> <id>` | Fails with `ERR_NOT_FOUND` if `id` never existed or is already tombstoned. Otherwise appends `TOMBSTONE` at `rev = latest_rev + 1` and returns `{"id","rev","op":"delete"}`. | `ERR_INVALID_ID`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_TORN_TAIL`, `ERR_IO` |
| `restore` | `blooddb restore <db> <id> --rev <R>` | `R` must be integer `>= 1` (else `ERR_INVALID_ARG`) and `<= latest_rev` (else `ERR_REV_OUT_OF_RANGE`). Resolves `id` at `R`; if absent or tombstoned at `R`, fails with `ERR_NOT_FOUND`. Otherwise appends a new `PUT` at `new_rev = latest_rev + 1` with the **exact original validated payload bytes** from the resolved revision. Returns `{"id","rev":new_rev,"restored_from_rev":resolved.rev,"op":"restore"}`. | `ERR_INVALID_ID`, `ERR_INVALID_ARG`, `ERR_REV_OUT_OF_RANGE`, `ERR_NOT_FOUND`, `ERR_CORRUPT`, `ERR_TORN_TAIL`, `ERR_IO` |
| `import` | `blooddb import <db> <jsonl_path> --id-field <field>` | Splits input strictly on `\n` (stripping trailing `\r` only; NEVER splitting on Unicode `U+2028`/`U+2029` inside JSON strings!). Skips empty/whitespace-only lines. Validates each line's **raw UTF-8 bytes** directly (no re-serialization!), extracts string `<field>`, appends via `put`. On line `K` failure, stops immediately, preserves the accepted prefix and reports physical line `K` and count `imported` of previously accepted nonblank lines on stderr, exits non-zero. | `ERR_INVALID_JSON`, `ERR_INVALID_ID`, `ERR_DUPLICATE_KEY`, `ERR_LIMIT_EXCEEDED`, `ERR_IO` |
| `export` | `blooddb export <db> --format jsonl [--all-revisions]` | Default: one line per live doc sorted by UTF-8 byte order of `id`: `{"id","rev","doc":<obj>}`. With `--all-revisions`: every record `1..latest_rev` (`{"id","rev","op","doc":<obj\|null>}`). **Note:** `export` is a human/external data interchange format — NOT a history-preserving backup/restore pipe into `import` (lossless history migration requires dedicated P1 `dump` / `load`). | `ERR_CORRUPT`, `ERR_IO` |
| `batch` | `blooddb batch <db>` (reads JSONL ops on stdin) | Opens `<db>` **once**, executes a stream of JSONL operation objects (`put`, `get`, `history`, `delete`, `restore`), emitting one JSON response object per line on stdout without repeating `O(S)` open scans per call. | Same per-op errors returned inline or non-zero exit on fatal I/O/corruption. |
| `recover` | `blooddb recover <source.bdb> --output <new.bdb>` | Non-destructive P0 torn-tail recovery: copies verified valid prefix (`0..valid_end_offset`) into new file `<new.bdb>` without touching `<source.bdb>`. Refuses if `<new.bdb>` exists or if source has mid-file / corrupt-CRC errors (`ERR_CORRUPT`). | `ERR_ALREADY_EXISTS`, `ERR_CORRUPT`, `ERR_IO` |

---

### Streaming details

A batch request is an object containing `op` and `id`. Put requires a `doc` object, restore requires an integer `rev` and get accepts an optional `rev`. The envelope permits no other fields. Doc bytes span the opening and closing braces, preserving internal whitespace. A blank line is ignored. The line limit is 16 MiB plus 64 KiB for the envelope. Exceeding that framing limit ends the stream. Invalid requests within the framing limit return one inline error and leave the session usable.

```jsonl
{"op":"put","id":"a","doc":{"n":1.2300}}
{"op":"get","id":"a","rev":1}
{"op":"history","id":"a"}
{"op":"delete","id":"a"}
{"op":"restore","id":"a","rev":1}
```

Standalone get and restore preserve verbatim input bytes. To keep one physical response per line, batch and export replace literal CR and LF whitespace in payloads with spaces. Escaped sequences in strings are unchanged. Import splits on LF, removes a final CR and skips empty lines and lines consisting of spaces and tabs.

## 3. CLI I/O & Exit Code Contract

- **stdout:** Data commands emit machine-readable JSON (single JSON object per command, or JSONL for `export` / `batch`).
- **stderr:** Structured JSON diagnostics (`{"error":{"code":"ERR_...","message":"..."}}`, plus `line`/`imported` on `import` errors). Never dump full user document payloads into error messages.
- **Stable Exit Codes:**

| Exit Code | Error Code(s) | Meaning |
|---:|---|---|
| `0` | — | Success |
| `1` | `ERR_IO`, `ERR_INTERNAL` | Unexpected I/O or runtime failure |
| `2` | `ERR_INVALID_ARG`, `ERR_INVALID_ID`, `ERR_INVALID_JSON`, `ERR_DUPLICATE_KEY`, `ERR_LIMIT_EXCEEDED`, `ERR_ALREADY_EXISTS` | Caller/input validation error |
| `3` | `ERR_NOT_FOUND`, `ERR_REV_OUT_OF_RANGE` | Missing document or invalid revision target |
| `4` | `ERR_CORRUPT`, `ERR_UNSUPPORTED_VERSION`, `ERR_TORN_TAIL` | Storage integrity / format error |

---

## 4. Core Invariants (Verified by Property & Conformance Tests)

1. **Monotonicity:** Every successful `put`, `delete`, or `restore` strictly increases `db.latest_rev` by `1`.
2. **History Immutability:** For any `id` and `R <= db.latest_rev`, no future mutation ever alters `get(id, R)`.
3. **Byte-Exact Restore Soundness:** After `restore(id, R)` succeeds with `new_rev`, the raw stored payload bytes of `get(id)` equal the raw stored payload bytes of `get(id, R)`, and `len(history(id))` increases by `1`.
4. **Tombstone Fidelity:** After `delete(id)` at `rev_d`, `get(id)` and `get(id, rev_d)` return `ERR_NOT_FOUND`, `get(id, rev_d - 1)` returns the prior live value, and `history(id)` ends with `{rev: rev_d, op: "delete", doc: null}`.
5. **Export Round-Trip Safety:** Every document accepted by `put` or `import` MUST be safely exportable to valid UTF-8 JSON without raising serialization or encoding errors.
6. **Reopen Determinism:** Closing and reopening a `.bdb` file produces an identical primary index and identical query/export outputs (tested on the real Blood storage engine in Stage C).
