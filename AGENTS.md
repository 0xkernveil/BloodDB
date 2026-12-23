# AGENTS.md — BloodDB Engineering & Agent Rules

## Project Status & Role
BloodDB is a local, versioned store for JSON, text and bytes implemented in **Blood** (`anomalyco/blood`).
The [public v0.4.1 experimental release](https://github.com/0xkernveil/BloodDB) is available under the [MIT license](LICENSE). The tested host is macOS arm64 with the pre-alpha Blood 0.0.19 compiler. Files are plaintext, writes use a single exclusive lock and physical power-loss durability is unverified. [Format 2](docs/format-v2.md) supports branches, snapshots, merge and optional versioned memory. Format 1 remains supported. Stage B is recorded in [the capability audit](research/blood-capabilities.md). Both G1 decisions were GO WITH LIMITATIONS on Blood 0.0.19. See the [roadmap](docs/roadmap-and-open-questions.md) for subsequent gates.

## Non-Negotiable Engineering Rules

1. **No Fabricated Language Claims or Syntax**
   - Do **not** invent Blood syntax, standard library module names, compiler CLI flags, or benchmark numbers.
   - Keep `src/` free of speculative Blood code until **Stage B (Capability Spike)** completes against an officially released compiler binary/source.
   - Always separate **VERIFIED** facts (with exact version, commit/tag, and command output) from **HYPOTHESIS / UNVERIFIED**.

2. **No Hidden Storage Engine Substitution**
   - Never back the BloodDB product core with SQLite, DuckDB, redb, or another existing database engine.
   - SQLite, DuckDB, JSONL, etc. live strictly under `benchmarks/baselines/` as comparison targets.
   - `reference/model.py` is strictly an in-memory behavioral oracle for differential and conformance tests — never a product engine or marketing performance baseline.

3. **Strict Stage Gate Discipline (`G0` → `G4`)**
   - Before writing product code in `src/`, run the **Stage B Capability Spike** and fill out [`research/blood-capabilities.md`](research/blood-capabilities.md) with actual compiler outputs (`VERIFIED` / `PARTIAL` / `UNAVAILABLE`).
   - Record a formal `GO` / `GO WITH LIMITATIONS` / `NO-GO` decision before finalizing [`docs/file-format.md`](docs/file-format.md).
   - If the Blood stdlib lacks verified durable sync (`fsync` / `F_FULLFSYNC`), label MVP strictly as `buffered-only experimental prototype` and never claim crash durability.
   - If the Blood stdlib lacks exclusive file locking, restrict MVP explicitly to single-process single-writer usage.

4. **Architecture Boundaries**
   - `codec` layer: pure record serialization/deserialization and checksum verification with **zero file I/O effects**.
   - `storage` layer: append-only file I/O, bounds checks, sync policy, torn-tail detection, and recovery.
   - `index` layer: derived `doc_id -> {latest_rev, offset, deleted}` state, always rebuildable from a valid log.
   - `api` layer: document semantics (`put`, `get`, `get --rev`, `history`, `delete`, `restore`), independent of CLI formatting.
   - `cli` / `adapters`: argv parsing, JSONL streaming import/export, JSON stdout, structured stderr, stable exit codes.

5. **Security, Supply Chain & Publication Hygiene**
   - Never run unverified binaries or pipe remote shell installers blindly without inspecting source, origin, and checksums.
   - Never publish the repository, create public releases, register package names, or post public social announcements without explicit owner approval.
   - Keep all datasets synthetic (`benchmarks/generate.py`); never commit secrets, personal data, or employer/work code.

6. **Correctness First, Honest Benchmarks Always**
   - All BloodDB implementations must pass the language-agnostic conformance suite (`reference/conformance.py`) and golden fixtures (`tests/fixtures/`).
   - Benchmark comparisons must match semantics (history vs non-history, durability mode, JSON validation, normalized output SHA-256 verification). Never hide losing benchmarks.
