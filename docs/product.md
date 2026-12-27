# BloodDB product specification

**v0.8.0-dev experimental** · Unreleased · See the [validation record](validation.md) and [platform matrix](platforms.md) for results by version and host.

BloodDB helps an application review and undo changes to local data. A developer can keep a known-good snapshot, let a script or agent edit a branch, inspect the difference and accept selected changes. The same operations work for JSON documents, prompt text, binary values, embeddings and directed links. All history lives in a single database file.

## Users and first workflows

| User | Workflow | Check |
| --- | --- | --- |
| Local application developer | Edit a configuration, retrieve an earlier revision, restore it as a new value | [Walkthrough](../examples/demo_walkthrough.sh) |
| Agent tool author | Change a document, its vector and an edge in one branch, check both heads before merge and inspect old search results | [Memory example](../examples/agent_memory.py) |
| Retrieval engineer | Filter a corpus, inspect the scores behind a lost hit and compare the same evaluation suite on two versions | [Query engine](query-engine.md#retrieval-regression) |
| Agent developer | Retrieve a bounded graph neighborhood from a snapshot, then trace the origin of a field | [Graph context](memory.md#graph-context-in-one-call) and [field provenance](branches.md#field-provenance) |
| Test or fixture author | Pin a baseline and compare alternate runs without copying every row | [Branches](branches.md) |
| Embedded application author | Integrate the engine via a C header, Python library or JavaScript volume | [Embedding](embedding.md) |

Use the CLI from any language that can run a process and consume JSONL. The native adapter exposes a C ABI on macOS and Linux and a Python wrapper. The JavaScript adapter executes WebAssembly with one volatile file. The [Node.js SDK](../bindings/node/README.md) exposes both CLI and WASM clients. The [MCP server](../mcp/README.md) gives agents scoped access over stdio. Blood implements storage and queries.

## Current boundaries

The default [format](format-v2.md) supports a single writer, grouped mutations, global revisions, named references, three-way merge and an optional scalar equality index. Full verification and explicit compaction use the logical history. A previous format is supported for reading, writing and migration. The [command contract](semantics.md) covers bounds, ambiguous write outcomes and the differences between export and backup.

There is no SQL planner, query language for joins, general transaction scripting, concurrent writer protocol, remote server, replication, access control, encryption or secure deletion. Applications must supply embeddings. Search is exhaustive. Automatic embedding, index training, fuzzy merging, automatic history deletion and background garbage collection are outside this build.

## Stage gates

| Gate | Exit Criterion |
|---|---|
| **G0 — Preparation Complete** | Docs, ADRs, competitor matrix, reference oracle, golden/property tests, dataset generator, and verified M4 baselines exist and run cleanly. |
| **G1 — Technical Feasibility** | Official Blood compiler installed and verified via `research/blood-capabilities.md`; explicit `GO` or `GO WITH LIMITATIONS` verdict recorded; `docs/file-format.md` locked to `v0`. |
| **G2 — Useful Prototype** | Blood P0 CLI implements full vertical slice, passes `reference/conformance.py --target cli`, recovery tests, and resource-limit tests. |
| **G3 — Credible Differentiation** | Honest apples-to-apples benchmarks against SQLite (TEXT & JSONB) and JSONL demonstrate concrete ergonomic, safety, or performance differentiation. |
| **G4 — Public Alpha** | README, limitations, security model, reproducible benchmark artifacts, license choice, demo walkthrough, and explicit owner release approval. |

G0 through G3 have [verified evidence](validation.md). See the [compiler audit](../research/blood-capabilities.md), [original comparison](../benchmarks/results/native_summary.md) and [current measurements](../benchmarks/results/v041.md). The [roadmap](roadmap-and-open-questions.md) records remaining risks. G4 is complete for the public `v0.4.1` experimental GitHub release (`0xkernveil/BloodDB`).
