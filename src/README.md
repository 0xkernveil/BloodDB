# `src/` — Blood Storage Engine Source (Awaiting Compiler Release)

This directory is intentionally empty during **Stage A (pre-release preparation)**.

Per [`AGENTS.md`](../AGENTS.md) and [`research/blood-capabilities.md`](../research/blood-capabilities.md):
- No speculative or uncompiled Blood source code is placed here prior to the public Blood compiler release.
- Immediately after the Blood compiler lands, **Stage B (Capability Spike)** will verify actual language primitives, compiler version/commit, stdlib I/O, JSON, collections, refinement types, and typed effects.
- Only after Stage B passes Gate `G1` (`GO` or `GO WITH LIMITATIONS`) and [`docs/file-format.md`](../docs/file-format.md) is promoted from `DRAFT` to `v0` will implementation begin here following this module layout:
  1. `codec` — pure binary framing, bounds validation, checksum
  2. `storage` — append-only file I/O, sync modes, torn-tail recovery
  3. `index` — derived primary index (`doc_id -> latest_rev, offset, deleted`)
  4. `api` — document operations (`put`, `get`, `history`, `delete`, `restore`)
  5. `cli` — CLI entrypoint, JSONL streaming import/export
