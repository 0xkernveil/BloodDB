# BloodDB Architecture

**Status:** Stage A Architecture Design (language-agnostic; exact Blood module syntax deferred to Stage B)  

## 1. Layered Design

```mermaid
flowchart TD
  CLI["CLI & JSONL Adapter"] --> API["Document API (put/get/history/delete/restore)"]
  API --> VAL["Validation & Revision Semantics"]
  VAL --> IDX["Derived Primary Index (in-memory)"]
  VAL --> STORE["Append-Only Storage Engine"]
  IDX --> STORE
  STORE --> CODEC["Pure Record Codec & Checksum (No I/O)"]
  STORE --> IO["File I/O Boundary (Fs / Clock Effects)"]
  IO --> DATA[("Local .bdb File")]
  DATA --> REC["Open-Time Verification & Recovery"]
  REC --> IDX
```

## 2. Layer Responsibilities & Boundaries

| Layer | Responsibility | Effect / Purity Boundary |
|---|---|---|
| **1. Codec (`codec`)** | Encode/decode file header and records; little-endian framing; bounds checks; checksum compute/verify; JSON object framing. | **Strictly pure.** Zero filesystem, clock, network, or environment effects. Directly unit- and fuzz-testable on raw byte slices. |
| **2. Storage (`storage`)** | Open/create `.bdb` file; append validated frames; random offset read; flush/sync policy (`buffered` vs `durable`); torn-tail detection; mid-file corruption error reporting. | **All file I/O lives here** behind Blood's `Fs` effect (if confirmed in Stage B), enabling deterministic in-memory fault injection (`EIO`, short writes, crash before sync). |
| **3. Derived Index (`index`)** | In-memory map `doc_id -> IndexEntry { latest_rev: u64, latest_offset: u64, deleted: bool }`, plus global `next_rev` and `file_end_offset`. | **Derived state only — never the sole source of truth.** Always deterministically reconstructible by scanning the valid log prefix on open. |
| **4. Document API (`api`)** | Enforces normative semantics (`docs/semantics.md`): ID/JSON validation, `prev_offset` chaining, monotonic revision assignment, `get(id, rev)` chain traversal, `history(id)`, tombstone `delete`, non-destructive `restore`. | Independent of CLI argument parsing and stdout formatting; cleanly reusable if an embedded library API is added post-MVP. |
| **5. CLI & Adapters (`cli`)** | Subcommand parsing, JSONL streaming `import`/`export`, machine-readable JSON stdout, structured diagnostics on stderr, stable exit codes. | Thin shell around Document API; zero storage format knowledge. |

## 3. Data Flow of Key Operations

### Open & Index Rebuild (P0)
1. Read and validate 64-byte file header (`magic`, `format_version`, flags). Reject unknown format version.
2. Sequentially scan records starting at offset `64`:
   - Validate frame header, bounds against remaining file size, `id_len`, `payload_len`, and `checksum`.
   - Validate monotonic `revision` (`rev == prev_rev + 1`) and valid backward pointer (`prev_offset == 0` for first record of an ID, or `prev_offset == index[id].latest_offset` and `prev_offset < current_offset`).
   - Update `index[id] = { latest_rev: rev, latest_offset: offset, deleted: (type == TOMBSTONE) }`.
3. **End-of-file handling:**
   - Clean EOF at exact record boundary → database opens cleanly in `clean` state.
   - Incomplete bytes at the **tail** (truncated header, truncated body, or bad checksum where `offset + record_len >= file_size` or remaining bytes cannot form a complete record) → report `TORN_TAIL` warning/status, stop replay at last valid record offset (`valid_end_offset`), and **never silently overwrite or auto-truncate** on read-only open.
   - Corrupt record followed by valid trailing records (mid-file corruption) → hard `CORRUPT_MIDFILE` error; refuse to open.

### Write Path (`put` / `delete` / `restore`)
1. Validate inputs (`id` constraints, JSON object syntax/depth/size, and for `restore`, resolve target historical payload first).
2. Look up `prev_offset = index[id].latest_offset` (or `0` if new ID).
3. Allocate `rev = last_rev + 1`.
4. Encode frame via pure `codec` (includes checksum).
5. Append frame at `valid_end_offset` via `storage` and apply configured sync mode (`buffered` or `durable`).
6. **Only after write/sync succeeds**, update `index[id]`, `last_rev`, and `valid_end_offset`. If write/sync fails, mark handle degraded/closed and return an error without advancing in-memory state.

### Read Path (`get`, `get --rev`, `history`)
- `get(id)`: O(1) lookup in `index[id]` → if missing or `deleted == true`, return `NOT_FOUND`; otherwise seek to `latest_offset`, decode & verify checksum, return document + revision.
- `get(id, rev)`: O(1) lookup in `index[id]` → walk `prev_offset` chain backward (`O(k)` where `k` is revisions of that specific document) until the first record with `record.revision <= rev` is found. If found and `PUT`, return it; if `TOMBSTONE` or none exists at `<= rev`, return `NOT_FOUND`.
- `history(id)`: O(1) lookup → walk `prev_offset` chain to `0`, reverse to chronological order (oldest → newest), return all revisions including tombstones.

## 4. Memory Scaling Honesty

The P0 primary index keeps one entry per unique `doc_id` in RAM:
- Memory scales as **O(number of unique document IDs)** (~`len(id) + 32–64 bytes` overhead per unique key depending on Blood's hash map implementation).
- Peak RSS therefore **cannot** be claimed as constant `≤ 64 MiB` across arbitrary unique-key counts.
- Bounded-memory (`≤ 64 MiB`) claims apply strictly to streaming operations that do not retain an unbounded resident index (e.g., streaming sequential scan/verify/export without full index, or bounded unique-key corpora).
- If P0 profiling on 1M+ unique keys shows resident index RAM or open-time rebuild is a bottleneck, P1 introduces a persisted index checkpoint or sparse/segmented on-disk index — not before measuring real P0 numbers.

## 5. Decisions Deferred to Stage B (Blood Capability Spike)

1. Exact Blood module/package layout and build system conventions.
2. Exact hash/checksum primitive (`CRC32C` vs `CRC32` vs `XXH3`) based on Blood stdlib availability and pure-Blood speed.
3. Exact `Fs` / `Clock` typed-effect signatures and whether `F_FULLFSYNC` / `fsync` / file locking exist in stdlib.
4. Which bounds invariants are proven via Blood refinement types at compile time vs enforced via runtime checks.
