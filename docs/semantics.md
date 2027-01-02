# BloodDB Normative Semantics Specification

## v0.9.0 command contract

The native CLI accepts `blooddb [--durability durable|buffered] [--lock-timeout-ms N] COMMAND DB ...`. The [command list](../src/main.blood) is available through `--help`. New files use [format 2](format-v2.md) unless `init DB --format v0` is requested. Legacy JSON IDs, object validation and numeric limits below apply to both formats. These additions govern format 2.

Optional global flags precede the command and may appear in either order. `--durability durable|buffered` defaults to `durable`. `--lock-timeout-ms N` defaults to `0`. `N` is a decimal integer from 0 to 60000; any other value returns `ERR_INVALID_ARG`.

### Values, revisions and views

- `put DB ID VALUE` stores a JSON object by default. `--type text` accepts UTF-8 including empty text and `--type bytes` accepts arbitrary bytes. Use `--stdin` or `--file PATH` for binary input, leading option words or long payloads. Each value may contain up to 16 MiB. Key length is 1–256 UTF-8 bytes.
- `get DB ID` returns `id` and `rev` with a `doc` object, `type:"text"` and `text`, or `type:"bytes"` and standard `base64`. `--raw` returns only the original bytes with no trailing newline. `history DB ID` lists the selected first-parent path in ascending order, including tombstones. `restore DB ID --rev N` appends a copy of the value at or before N. The source must have been live.
- `--rev N` requires a positive revision no later than the file's global high-water mark. It acts as a ceiling within the selected history. A revision on a sibling branch never exposes that branch's rows. `--commit 0` selects the empty view. A single commit may contain multiple revisions. A metadata operation may consume a generation without consuming a revision.
- Read a view with one of `--snapshot NAME`, `--branch NAME` or `--commit N`. `use DB NAME` changes shared selection. Prefer `--branch NAME` for independent clients. [Branches and merge](branches.md) defines view selection, diff endpoints, guarded writes, ambiguity handling and retention.
- `status DB` distinguishes `latest_rev` (file-wide) from `head_rev` and `commit` (active view). The same response includes the required feature mask, retention floor, overlay, memory and scalar index state.

- [Parquet export](parquet.md) streams one visible revision per live document. Its stdout is binary.
- [Retrieval gates](branches.md#retrieval-gates) compare the target with the staged merge under the same lock.

### Locking

Regular database files use advisory shared or exclusive locks. The default `--lock-timeout-ms 0` keeps the historical fail-fast behavior: a contended lock returns `ERR_IO` immediately. A positive timeout retries only Blood `IoKind.WouldBlock` until the monotonic deadline, using sleeps that start at 1 ms and double up to 50 ms. Other I/O errors, including permission failures and hard-link rejection after the lock, are not retried. When the deadline expires the command still returns `ERR_IO` and exit 1. The C ABI, Python adapter and WASM entry accept a leading `--lock-timeout-ms N` pair before the command. WASM volumes do not contend across instances.

### Recovery

`recover DB --output NEW_DB [--fallback-slot]` writes a separate file. Only explicit `--fallback-slot` authorizes rollback to an older valid root after corruption. When used, rollback reports `fallback_slot: true`, `dropped_gen` and `recovered_gen`. See [durability and recovery](durability.md) for the risks of buffered writes and the limits of repair.

### Streams and queries

- [`get-many DB (--branches NAMES | --branches-prefix PREFIX) --keys KEYS [--limit N]`](branches.md#reading-keys-across-branches) emits one NDJSON row per branch and key under one shared lock. Missing keys and tombstones yield `found: false`. An unknown explicit branch fails the command.
- `search DB --text QUERY [--vector ARRAY]` uses [BM25 and optional hybrid ranking](query-engine.md#text-and-hybrid-search). `vector DB search` performs exact cosine ranking. Either accepts `--explain`. Select one branch, snapshot or commit, or give a positive revision ceiling on the active branch with `--rev` or `--at`.
- [`--where` predicates](query-engine.md#filtering-by-metadata) apply before statistics and ranking. Multiple predicates and the key prefix must all match. `search-diff`, `bisect` and `eval` evaluate the same scope separately at each view.
- [`context`](memory.md#graph-context-in-one-call) ranks seeds and expands graph edges under one shared lock. Apply prefix and metadata constraints to every node. The node budget includes seeds. Check `truncated` when interpreting an incomplete neighborhood.
- [`blame DB ID`](branches.md#field-provenance) reports the origin of each current JSON field on the selected first-parent path. A history cutoff may leave only a lower bound on field age and an unknown commit.
- `batch DB` accepts the operations in the legacy examples below, plus typed puts. Use exactly one of `doc`, `text` and `base64`. Blank lines are ignored. Nonfatal validation and lookup errors are replies in the stream. Each successful mutation is independent. A framing, storage or integrity failure may end the session.
- `batch DB --atomic` accepts mutations only. Replies follow publication. A rejected request includes its physical line number and leaves the group unpublished. Earlier staged edits affect subsequent writes. Restore sources are read from committed history. The group limit is 65,536 frames and 32 MiB of encoded row data. A format 2 batch input line is limited to 32 MiB.
- `import DB FILE --id-field FIELD` reads raw JSONL objects. It commits groups after 16,384 rows or 8 MiB of staged rows. An invalid object can leave a committed prefix. Use the atomic batch option for all-or-nothing edits.
- `scan DB [--prefix KEY] [--where PREDICATE]... [--keys]` lists current live values or just ID, revision and type in UTF-8 key order. `export DB --format jsonl [--prefix KEY] [--where PREDICATE]...` emits live envelopes. With `--all-revisions` it follows the selected first parent history, including deletes, and rejects `--where`. JSONL export omits the rest of the graph and can change whitespace. `dump DB --output ARCHIVE` followed by `load NEW_DB ARCHIVE` retains the full logical history.
- `index DB create --field NAME` declares one top-level scalar index in the active view. `find DB --field NAME --eq '"done"'` matches a JSON string. `--eq 1` and `--eq 1.0` are distinct. See [query rules](query-engine.md). For memory-enabled files see [vectors and edges](memory.md).

### Outcomes

Success is exit 0. Standalone errors are JSON on stderr. A streaming consumer must check final status even if output has already arrived. Native ABI callers use the [packed result](embedding.md).

Python `Database.execute` and `Session.execute` raise `ValueError` for negative or non-`int` capacities, including booleans, before executing a command. A valid but undersized buffer raises `ResponseTooLarge` **after** execution. See [native calls](embedding.md#native-calls).

| Exit | Meaning |
| ---: | --- |
| 1 | `ERR_REGRESSION` when `eval --fail-on-regression` detects an aggregate decrease beyond the [scoring tolerance](query-engine.md#retrieval-regression). The diagnostic includes `error.report`. |
| 1 | I/O or internal failure. An interrupted write may have committed. Inspect the file before retrying. |
| 2 | Invalid input, limits, existing destination, disabled memory module, invalid vector, edge or reserved key |
| 3 | Missing data, out-of-range or pruned history, unavailable index |
| 4 | Corruption, torn tail or unsupported format |
| 5 | `ERR_CONFLICT`, `ERR_AMBIGUOUS_BASE`, `ERR_HEAD_CHANGED` or `ERR_PINNED` |

`merge --dry-run` (alias `--preview`) reports proposed changes and unresolved keys as data. A real merge with unresolved keys aborts. See [publication and recovery](durability.md) for failure semantics.

---

## Historical v0.1 contract

The following is the original format 1 contract. Its full-open behavior, transaction limits and four nonzero exit classes describe that format only.

**v0.1 CLI and Python oracle** · 2026-12-23

The [native CLI](../src/main.blood) and the [behavioral oracle](../reference/model.py) share the operation contract below. The oracle models logical state. Files, locking, sync and recovery are exercised against the compiled executable.

The optional global flags `--durability durable|buffered` and `--lock-timeout-ms N` precede the command. The durability default is `durable`. The lock-timeout default is `0`. See the [failure policy](durability.md) for per-record sync and ambiguous write errors.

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

Standalone get and restore preserve verbatim input bytes. To keep one physical response per line, batch and JSONL export replace literal CR and LF whitespace in payloads with spaces. Escaped sequences in strings are unchanged. Import splits on LF, removes a final CR and skips empty lines and lines consisting of spaces and tabs.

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
