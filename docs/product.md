# BloodDB Product Specification

**v0.1 experimental** · 2026-12-23 · Local Mac build

## 1. Product Vision

> **BloodDB — a local-first, versioned JSON document store written in Blood.**  
> Store documents locally, query their history, and restore earlier versions without running a database server.

Mental model: *SQLite meets Git for JSON* (a UX metaphor — not wire compatibility with SQLite/Git, SQL, branching, or delta deduplication).

## 2. Target Users & Core Workflows

Primary user: an individual developer who already stores structured JSON/JSONL data locally and hits the friction ceiling of raw files without wanting a client-server database.

| Scenario | Current Pain | BloodDB Value |
|---|---|---|
| Local CLI / desktop app state | Manual JSON files lack audit trails, corruption checks, and fast ID lookup | Single `.bdb` file with `put`, `get`, `history`, `restore` |
| Development & test fixtures | Destructive mutations force manual backup/restore of test state | Read any document at `--rev N`; non-destructive `restore` |
| Event / log corpora (JSONL) | Repeated linear scans over large JSONL files | Streaming `import`, one open `batch` session for repeated primary-key lookups, deterministic `export` |
| AI agents & local automation | Persisting tool outputs & configs safely with rollback | Deterministic monotonic revisions + strict JSON stdout CLI |

## 3. Scope Boundaries

### P0 — Minimum Vertical Slice (First Public Alpha Target)
- Single-file local database (`init`, open existing file).
- Document model: non-empty UTF-8 string ID + valid UTF-8 JSON **object** payload; storage metadata separated cleanly from user JSON; verbatim raw payload preservation.
- Operations: `put` (inline JSON, `--stdin`, or `--file`), `get`, `get --rev`, `history`, `delete` (tombstone), `restore`, `import` (JSONL), `export` (JSONL), streaming `batch` mode (single open handle), and safe non-destructive `recover <src> --output <dst>` for torn tails.
- Append-only binary log with monotonic 1-based global revisions, header-protected `header_crc32c`, and full-frame `frame_crc32c`.
- Derived primary index (`doc_id -> {latest_rev, offset, deleted}`) rebuilt from the log on open, with end-to-end CLI latency, open time, and isolated peak RSS measured.
- Conservative format/bounds validation (`TORN_TAIL` strictly for physically incomplete trailing frames; bad CRC on complete frame is always `ERR_CORRUPT`).
- Single local file, single writer process; honest `buffered` vs `durable` modes (Stable per record by default on the tested Mac).
- Deterministic CLI (JSON/JSONL stdout, diagnostics on stderr, stable exit codes), conformance tests, `FaultFs` DST tests, and reproducible benchmarks.

### P1 — Post-P0 Extensions (Only After P0 Is Solid & Verified)
- Persisted derived index checkpoint (bound to `database_uuid` + checksum) with separate fast-open vs full `verify` modes.
- O(1) read-only named snapshots (`snapshot create/list`, `get --snapshot <name>`).
- Lossless history transfer (`dump` / `load`) distinct from `export` / `import`.
- Explicit atomic batch commit (using commit marker protocol) and in-place `repair` (with automatic backup).
- Single secondary index on a declared scalar JSON field for exact-match current-state lookup (`index create --field X`, `find --field X --eq Y`).
- Optional timestamp queries if Blood exposes a verified clock API (revision remains authoritative order).
- Large-scale (1 GB / 10 GB) and native SQLite C/CLI benchmark runs.

### Explicit Non-Goals (Out of Scope for Alpha)
- SQL engine, joins, ad-hoc query planner, aggregations.
- Network server, replication, clustering, distributed consensus.
- Multi-writer MVCC or arbitrary multi-statement ACID transactions.
- Encryption at rest, ACLs, authentication, tamper-proof cryptographic logs.
- Automatic history compaction, physical erasure/GDPR deletion, Git-style branching/merging.
- Full-text search, vector search, public multi-language FFI SDKs (P0 is a standalone local CLI/storage engine).

## 4. Stage Gates (`G0` → `G4`)

| Gate | Exit Criterion |
|---|---|
| **G0 — Preparation Complete** | Docs, ADRs, competitor matrix, reference oracle, golden/property tests, dataset generator, and verified M4 baselines exist and run cleanly. |
| **G1 — Technical Feasibility** | Official Blood compiler installed and verified via `research/blood-capabilities.md`; explicit `GO` or `GO WITH LIMITATIONS` verdict recorded; `docs/file-format.md` locked to `v0`. |
| **G2 — Useful Prototype** | Blood P0 CLI implements full vertical slice, passes `reference/conformance.py --target cli`, recovery tests, and resource-limit tests. |
| **G3 — Credible Differentiation** | Honest apples-to-apples benchmarks against SQLite (TEXT & JSONB) and JSONL demonstrate concrete ergonomic, safety, or performance differentiation. |
| **G4 — Public Alpha** | README, limitations, security model, reproducible benchmark artifacts, license choice, demo walkthrough, and explicit owner release approval. |

G0, G1 and G2 have local evidence. See [compiler limitations](../research/blood-capabilities.md) and [fault coverage](durability.md). The [G3 measurements](../benchmarks/results/native_summary.md) separate repeated operations from the cost of starting a new process. The implementation is private. G4 remains pending owner review.
