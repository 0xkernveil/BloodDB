# BloodDB Product Specification

**Version:** 0.1 (Pre-Release Stage A)  
**Date:** 2026-12-13  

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
| Event / log corpora (JSONL) | Repeated linear scans over large JSONL files | Streaming `import`, primary-key lookup, deterministic `export` |
| AI agents & local automation | Persisting tool outputs & configs safely with rollback | Deterministic monotonic revisions + strict JSON stdout CLI |

## 3. Scope Boundaries

### P0 — Minimum Vertical Slice (First Public Alpha Target)
- Single-file local database (`init`, open existing file).
- Document model: non-empty UTF-8 string ID + valid JSON **object** payload; storage metadata separated cleanly from user JSON.
- Operations: `put`, `get`, `get --rev`, `history`, `delete` (tombstone), `restore`, `import` (JSONL), `export` (JSONL).
- Append-only binary log with monotonic 1-based global revisions and per-record checksum.
- Derived primary index (`doc_id -> {latest_rev, offset, deleted}`) rebuilt from the log on open, with open time and RSS measured.
- Strict format/bounds validation and explicit torn-tail detection on open.
- Single local file, single writer process; honest `buffered` vs `durable` modes (contingent on Stage B verification).
- Deterministic CLI (JSON/JSONL stdout, diagnostics on stderr, stable exit codes), conformance tests, fault-injection tests, and reproducible benchmarks.

### P1 — Post-P0 Extensions (Only After P0 Is Solid & Verified)
- Explicit atomic batch commit (using commit marker protocol, separate from simple streaming import).
- Persisted derived index / checkpoint file to accelerate open time on large corpora.
- Single secondary index on a declared scalar JSON field for exact-match current-state lookup (`index create --field X`, `find --field X --eq Y`).
- Explicit `verify` and safe `repair` (with backup) commands for torn tails.
- Optional timestamp queries if Blood exposes a verified monotonic/wall clock API (revision number remains authoritative order).
- Large-scale (1 GB / 10 GB) benchmark runs.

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
