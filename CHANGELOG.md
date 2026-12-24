# Changelog

## [0.5.0] - 2026-12-24

### Added

- The [MCP server](mcp/README.md) exposes 19 tools over stdio. Scope access to one database or a trusted directory. The server uses the C ABI when available, selects a CLI fallback at startup and never retries a write after an uncertain result.
- The [interactive WASM playground](docs/embedding.md#offline-playground) walks through rejecting or merging an agent's edits, restoring a key and comparing vector and graph results across branches. Run `make wasm` to build a self-contained offline page and an identical GitHub Pages artifact.
- The [Node.js and TypeScript SDK](bindings/node/README.md) provides `openCli(path)` for a native file and `await openWasm()` for an in-memory database. The checkout-local ES module includes declarations and has no npm dependencies.
- Linux x86-64 builds and [native verification](docs/validation.md) from [@SemihMutlu07](https://github.com/SemihMutlu07) in [PR #1](https://github.com/0xkernveil/BloodDB/pull/1). Linux arm64 also has pinned compiler downloads and a native CI target.
- [GitHub Actions CI](.github/workflows/ci.yml) targets macOS arm64 and both Linux architectures. A separate [Pages workflow](.github/workflows/pages.yml) tests the generated playground before deployment from `main`.

### Changed

- One [bootstrap script](scripts/bootstrap.sh) selects the host, verifies the release manifest, archive and compiler, and supports `--print` for inspecting pins. The original macOS entry point still works.
- Native builds and Python select `libblooddb.so` on Linux and `libblooddb.dylib` on macOS. The on-disk format and sync policy are unchanged.
- The [agent skill](skills/blooddb/SKILL.md) covers guarded merges, rollback and recovery after an interrupted response.

### Fixed

- MCP preserves JSON numbers across both backends and negotiates away from unsupported protocol revisions.
- Node merge review rejects a source branch that changes between diff and preview.
- WASM accepts literal keys and branches named `--file` while rejecting filesystem input.

### Known limitations

- The integrated suite ran on macOS arm64. Linux x86-64 results cover PR #1. Linux arm64 has cross-link evidence only. Hosted CI, browser layout checks for the new guides and in-app agent tests are pending. See [validation](docs/validation.md).
- Files and history are plaintext. Each file allows one writer at a time. Physical power-loss durability is unverified. Export WASM data before closing the page.

## [0.4.1] - 2026-12-23

### Added

- [Versioned memory](docs/memory.md) stores embeddings and directed links alongside documents. Atomic batches update all three together. Exact cosine search and graph queries follow the selected branch or historical view.
- [Apple M4 benchmarks](benchmarks/results/v041.md) cover storage, history and vector workloads. The [verification record](docs/validation.md) includes native bindings, browser interchange, fault injection and file compatibility on macOS arm64.

### Changed

- Bounded bulk staging, balanced page splits and coalesced reads reduce work on large histories. Compaction can emit packed pages that older readers reject with `ERR_UNSUPPORTED_VERSION`. Keep the original file when testing upgrades.
