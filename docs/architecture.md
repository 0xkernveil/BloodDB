# BloodDB Architecture

**Status:** Stage A Architecture Design (Hardened Post-Audit; exact Blood syntax deferred to Stage B)  

## 1. Layered Design

```mermaid
flowchart TD
  CLI["CLI, Batch & JSONL Adapter"] --> API["Document API (put/get/history/delete/restore/recover)"]
  API --> VAL["Validation & Revision Semantics"]
  VAL --> IDX["Derived Primary Index (in-memory)"]
  VAL --> STORE["Append-Only Storage Engine"]
  IDX --> STORE
  STORE --> CODEC["Pure Record Codec & CRC32C (No I/O)"]
  STORE --> IO["File I/O Boundary (Fs / Clock Effects)"]
  IO --> DATA[("Local .bdb File")]
  DATA --> REC["Open-Time Verification & Non-Destructive Recovery"]
  REC --> IDX
```

## 2. Layer Responsibilities & Boundaries

| Layer | Responsibility | Effect / Purity Boundary |
|---|---|---|
| **1. Codec (`codec`)** | Encode/decode 64B file header and 40B-header records; little-endian framing; `header_crc32c` + `frame_crc32c`; strict JSON/UTF-8/depth/numeric validation on raw bytes. | **Strictly pure.** Zero filesystem, clock, network, or environment effects. |
| **2. Storage (`storage`)** | Open/create `.bdb` file; append validated frames; random offset read; sync policy (`buffered` vs `durable`); conservative `TORN_TAIL` vs `ERR_CORRUPT` detection; `recover --output`. | **All file I/O lives here** behind Blood's `Fs` boundary (`ADR-004`), enabling deterministic `FaultFs` simulation testing. |
| **3. Derived Index (`index`)** | In-memory map `doc_id -> IndexEntry { latest_rev: u64, latest_offset: u64, deleted: bool }`, plus `last_rev` and `valid_end_offset`. | **Derived state only.** Deterministically rebuildable from the valid log prefix on open. |
| **4. Document API (`api`)** | Enforces `docs/semantics.md`: ID/JSON validation, `prev_offset` chaining, monotonic revisions, `get(id, rev)` walk, `history(id)`, tombstone `delete`, byte-exact `restore`, `recover`. | Independent of CLI parsing/formatting; directly reusable by `batch` mode and future library bindings. |
| **5. CLI & Adapters (`cli`)** | Subcommand parsing, `put --stdin` / `--file`, JSONL streaming `import`/`export`, persistent-handle `batch` mode, JSON stdout, structured stderr, stable exit codes. | Thin shell around Document API; zero wire-format knowledge. |

## 3. Open-Time Scaling & The CLI Invocation Cliff (Honest Engineering Analysis)

In P0, opening a `.bdb` file scans the log sequentially (`O(S)` where `S` is total file bytes) to validate frames and rebuild the derived primary index:
- **Known Architectural Risk:** Invoking independent CLI commands (`blooddb get db id`, `blooddb put db id ...`) repeatedly on a growing 100 MiB+ database repeats the `O(S)` full-file scan on every process invocation (1,000 separate `get` invocations on a 43 MiB log would scan ~43 GiB total!).
- **P0 Mitigation (`blooddb batch <db>`):** P0 ships a streaming stdin/stdout `batch` mode (no daemon, no sockets, no network) that opens `<db>` **once** and serves a stream of JSONL operations at true O(1) lookup / O(1) append cost per operation.
- **Mandatory Measurement:** End-to-end CLI invocation latency (`process start -> open -> op -> stdout -> exit`) MUST be benchmarked at 1, 10, 100, and 1000 MiB in Stage C.
- **P1 Resolution (Persisted Index Checkpoint):** Driven by those measurements, P1 adds a persisted index checkpoint bound to `database_uuid` + `valid_end_offset` + checksum, explicitly separating **fast-open mode** (trusting verified checkpoint + scanning only new tail) from full **`verify` mode** (re-verifying every historical byte/CRC).

## 4. Write & Read Paths

### Write Path (`put` / `delete` / `restore`)
1. Validate raw UTF-8 inputs (`id`, JSON object, depth, numeric bounds, no duplicate keys) without lossy re-serialization.
2. Refuse immediately if database opened with `TORN_TAIL` (user must run `blooddb recover <src> --output <dst>` first).
3. Resolve `prev_offset = index[id].latest_offset` (or `0` if new ID); allocate `rev = last_rev + 1` (checked against `u64::MAX`).
4. Encode 40B header (`header_crc32c`) + raw `id_bytes` + raw `payload_bytes` + `frame_crc32c` via pure `codec`.
5. Append frame via `storage` (retrying short writes until complete) and apply sync mode (`buffered` or `durable`).
6. **Only after write/sync succeeds**, update `index[id]`, `last_rev`, and `valid_end_offset`.

### Read Path (`get`, `get --rev`, `history`)
- `get(id)`: O(1) lookup in `index[id]` → seek to `latest_offset` → decode & verify `header_crc32c` and `frame_crc32c` → emit raw validated JSON payload.
- `get(id, rev)`: O(1) lookup → walk `prev_offset` chain backward (`O(k)` for document's `k` revisions) checking strict monotonic decrease of offset/revision and matching `id`.
- `history(id)`: O(1) lookup → walk `prev_offset` chain to `0` → reverse to chronological order.

## 5. Memory Scaling Honesty

- Primary index RAM scales as **O(number of unique document IDs)**. Peak RSS is **not** constant `≤ 64 MiB` across arbitrary unique-key counts; bounded-memory claims apply strictly to streaming operations without unbounded resident indexes.
- Every benchmark reports isolated per-process peak RSS.
