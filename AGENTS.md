# AGENTS.md — BloodDB Engineering & Agent Rules

## Project Status & Role
BloodDB is a local, versioned store for JSON, text and bytes implemented in **Blood** (`anomalyco/blood`).
**v0.6.0 experimental** is [MIT licensed](LICENSE) and uses pre-alpha Blood 0.0.23. Local full-suite records include macOS arm64 and Linux x86_64 on Blood 0.0.22. Hosted CI has passed `make test-all` on Linux x86_64 and Linux arm64. Check the [platform matrix](docs/platforms.md) and [validation record](docs/validation.md). Files are plaintext, writes use a single exclusive lock and physical power-loss durability is unverified. [Format 2](docs/format-v2.md) supports branches, snapshots, merge and optional versioned memory. Format 1 remains supported. Stage B is recorded in [the capability audit](research/blood-capabilities.md). Both G1 decisions were GO WITH LIMITATIONS on Blood 0.0.19. See the [roadmap](docs/roadmap-and-open-questions.md) for subsequent gates.

## Non-Negotiable Engineering Rules

1. **No Fabricated Language Claims or Syntax**
   - Do **not** invent Blood syntax, standard library module names, compiler CLI flags, or benchmark numbers.
   - Verify all changes against the pinned Blood compiler (`make test` / `make test-all`).
   - Always separate **VERIFIED** facts (with exact version, commit/tag, and command output) from **HYPOTHESIS / UNVERIFIED**.

2. **No Hidden Storage Engine Substitution**
   - Never back the BloodDB product core with SQLite, DuckDB, redb, or another existing database engine.
   - SQLite, DuckDB, JSONL, etc. live strictly under `benchmarks/baselines/` as comparison targets.
   - `reference/model.py` is strictly an in-memory behavioral oracle for differential and conformance tests — never a product engine or marketing performance baseline.

3. **Explicit Durability & Feature Gating**
   - Never claim durability, crash safety, or cross-platform support beyond what is verified in [`docs/validation.md`](docs/validation.md) and [`docs/durability.md`](docs/durability.md).
   - Gate any new on-disk format capability behind `required_features` bits so older readers fail closed (`ERR_UNSUPPORTED_VERSION`).

4. **Architecture Boundaries**
   - `codec` layer: pure record serialization/deserialization and checksum verification with **zero file I/O effects**.
   - `storage` layer: append-only file I/O, bounds checks, sync policy, torn-tail detection, and recovery.
   - `index` layer: persistent/derived index state, always rebuildable from a verified log.
   - `api` layer: document, branch, snapshot, merge, and memory semantics, independent of CLI formatting.
   - `cli` / `adapters`: argv parsing, JSONL streaming import/export, C ABI / Python / WASM bridges, MCP and Node.js clients, JSON stdout, structured stderr, stable exit codes.

5. **Security & Supply Chain Hygiene**
   - Never run unverified binaries or pipe remote shell installers blindly without inspecting source, origin, and checksums.
   - Keep all datasets synthetic (`benchmarks/generate.py`); never commit secrets, personal data, or private fixtures.

6. **Correctness First, Honest Benchmarks Always**
   - All BloodDB implementations must pass the language-agnostic conformance suite (`reference/conformance.py`) and golden fixtures (`tests/fixtures/`).
   - Benchmark comparisons must match semantics (history vs non-history, durability mode, JSON validation, normalized output SHA-256 verification). Never hide losing benchmarks.
