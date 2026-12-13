# BloodDB

> **Status: Experimental Pre-Release (Stage A — Specification, Oracle & Baselines Ready)**  
> The Blood compiler (`anomalyco/blood`) has not been publicly released yet as of **2026-12-13**.  
> No Blood storage engine code has been written or benchmarked yet. All performance targets below are design hypotheses, not measured BloodDB results.

**BloodDB — a local-first, versioned JSON document store written in Blood.**

Store JSON documents in a single local file, query their revision history, and restore earlier versions without running a database server.

Mental model: *SQLite meets Git for JSON* — a UX metaphor for single-file local simplicity plus native document history (not SQLite/Git wire compatibility, SQL support, branching, or deduplication).

---

## Why BloodDB?

Structured local data often falls into an awkward gap:
- Plain `.json` / `.jsonl` files are easy to inspect, but updating individual documents and keeping revision history quickly turns into brittle custom scripts.
- Embedded KV engines (`redb`, LMDB) are fast, but require designing your own JSON validation, revision chains, and CLI tooling.
- General-purpose SQL databases (`SQLite`) are rock-solid, but versioned document history requires managing dual tables (`current` + `history`), manual revision triggers/indexes, and custom restore logic.

### Concrete Use Cases (Beyond AI)

1. **Local developer tooling & config/state snapshots**  
   A desktop app or local CLI stores user profiles, project configs, or task state in one `.bdb` file. Bad state transitions can be inspected via `history` and rolled back cleanly via `restore` without destroying the audit trail.
2. **Event/log ingestion with fast ID lookup & auditability**  
   Import a JSONL export into a local `.bdb` file, fetch any document by ID without rescanning the entire file, inspect how a specific record evolved over updates, and export back to JSONL.
3. **AI agents & local workflow state (optional scenario)**  
   Persist tool outputs, plans, and evolving JSON state locally with deterministic revision numbers and safe non-destructive rollback.

---

## Planned CLI Interface (Proposed — Not Yet Implemented)

> The commands below represent the planned P0 CLI contract specified in [`docs/semantics.md`](docs/semantics.md). Exact flags may be refined after the Blood compiler capability spike.

```bash
blooddb init demo.bdb
blooddb import demo.bdb events.jsonl --id-field id
REV1=$(blooddb put demo.bdb task-42 '{"status":"pending","priority":2}' | python3 -c "import json,sys; print(json.load(sys.stdin)['rev'])")
blooddb put demo.bdb task-42 '{"status":"completed","priority":2}'
blooddb get demo.bdb task-42
blooddb history demo.bdb task-42
blooddb get demo.bdb task-42 --rev "$REV1"
blooddb restore demo.bdb task-42 --rev "$REV1"
blooddb export demo.bdb --format jsonl
```

For documents larger than OS `ARG_MAX` (e.g., >1 MiB on macOS), P0 supports `blooddb put demo.bdb large-1 --stdin` (or `--file doc.json`). For multi-operation scripts without repeating per-command log open scans, P0 provides `blooddb batch demo.bdb < ops.jsonl`. After an interrupted write leaving a torn tail, P0 provides non-destructive `blooddb recover demo.bdb --output demo_recovered.bdb`.

---

## Planned Guarantees vs. Explicit Limitations

### Targeted in P0 (Subject to Stage B Blood Capability Verification)
- Single local append-only `.bdb` file; one writer process at a time.
- Strict JSON object validation (UTF-8, nesting depth, configurable size bounds).
- Global monotonically increasing 1-based revision numbers; immutable historical records.
- Non-destructive `delete` (tombstone) and non-destructive `restore` (appends a new revision).
- Per-record checksum to detect accidental corruption and explicit detection of truncated tails on open.
- Explicit separation between `buffered` and `durable` write modes (`durable` enabled **only** if Blood provides verified OS disk-sync primitives).

### Explicit Non-Goals & Limitations (Early Alpha)
- **Not production-ready.** Early releases will be experimental alpha.
- **No SQL, no network server, no distributed replication, no multi-writer MVCC.**
- **No encryption, ACLs, or cryptographic tamper-proofing.** Checksums detect accidental bit-rot/truncation, not adversarial tampering.
- **Logical delete != physical erasure.** Tombstones preserve prior revisions in the log; do not treat `delete` as GDPR erasure or secret scrubbing.
- **Not yet an embedded FFI library** for Python/JS/Rust — P0 targets a standalone local CLI/storage engine.

---

## When to Use SQLite Instead

Use **SQLite** (especially with WAL + JSONB) instead of BloodDB when you need:
- Production-proven durability, crash recovery, and decades of battle-tested storage engineering.
- Complex relational queries, joins, aggregations, ad-hoc indexes, or multi-statement ACID transactions.
- Concurrent multi-process access or mature native drivers in Python, Go, Rust, JS, C/C++, etc.

BloodDB only earns its place if it delivers a simpler native document-versioning UX **and** reproducible, apples-to-apples performance or safety advantages documented in [`benchmarks/results/`](benchmarks/results/).

---

## Repository Structure

```text
blooddb/
├── AGENTS.md                   # Engineering guardrails & stage gates
├── docs/
│   ├── product.md              # Vision, target users, P0/P1 scope, G0-G4 gates
│   ├── architecture.md         # Layered codec/storage/index/API/CLI design
│   ├── semantics.md            # Normative operation, revision & error spec
│   ├── file-format.md          # DRAFT v0 binary layout (pending Stage B)
│   ├── durability.md           # Buffered vs durable modes & torn-tail recovery
│   ├── security-model.md       # Threat model, refinement targets & non-claims
│   ├── benchmark-methodology.md# Honest B1-B8 comparison protocol
│   ├── query-engine.md         # Runtime vs zero-DOM fast path vs compile-time specialization
│   ├── roadmap-and-open-questions.md # Post-MVP roadmap (CAS, snapshots, branches, merge) & open Qs
│   └── decisions/              # ADRs (001-005)
├── research/
│   ├── competitors.md          # Verified 12-system competitor matrix (checked 2026-12-13)
│   └── blood-capabilities.md   # Stage B 20-capability compiler audit runbook (P0/P1/P2)
├── reference/
│   ├── model.py                # Minimal in-memory Python behavioral oracle
│   └── conformance.py          # Language-agnostic conformance & diff runner
├── tests/
│   ├── fixtures/               # Golden JSONL, edge cases, corruption & scenarios
│   ├── expected/               # Golden expected outputs
│   └── test_oracle.py          # Unittest + property test suite
├── benchmarks/
│   ├── generate.py             # Deterministic seeded JSONL & history generator
│   ├── baselines/              # SQLite (TEXT & JSONB) and JSONL baselines
│   ├── run_baselines.py        # Single-command reproducible benchmark runner
│   └── results/                # Raw CSV/JSON & summary reports
├── src/                        # Reserved for real Blood code post-release
└── examples/                   # Walkthrough templates
```

---

## Reproducing Stage A Artifacts Today

Requires Python 3.10+ (tested on macOS arm64 Apple M4, Python 3.14.5, SQLite 3.53.1 with JSONB). Zero external pip packages required.

```bash
# 1. Run all oracle golden tests, corruption tests, and randomized property tests
python3 -m unittest discover -s tests -v

# 2. Run the language-agnostic conformance suite against the reference oracle
python3 reference/conformance.py --target oracle

# 3. Run reproducible baseline benchmarks (SQLite TEXT, SQLite JSONB, JSONL)
python3 benchmarks/run_baselines.py --profile smoke
python3 benchmarks/run_baselines.py --profile standard
```

---

## Project Gates

- **G0 (Preparation Complete):** Specs, ADRs, competitor matrix, oracle, conformance fixtures, and measured baselines ready.
- **G1 (Technical Feasibility):** Official Blood compiler verified via Stage B capability spike (`GO` / `GO WITH LIMITATIONS` / `NO-GO`).
- **G2 (Useful Prototype):** Blood P0 CLI passes full conformance suite (`reference/conformance.py --target cli`) + fault-injection tests.
- **G3 (Credible Differentiation):** Reproducible benchmarks on identical workloads show concrete value vs. SQLite/JSONL.
- **G4 (Public Alpha):** Docs, limitations, security model, reproducible benchmarks, license selection, and owner sign-off complete.

---

## License & Affiliation

- **License:** [MIT](LICENSE)
- **Name:** `BloodDB` (locked by owner; standalone local repository, not yet published publicly).
- **Affiliation:** Independent personal research project. Not officially affiliated with Anomaly / OpenCode or the Blood language team.
