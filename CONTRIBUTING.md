# Contributing to BloodDB

BloodDB v0.8.0-dev is experimental and [MIT licensed](LICENSE). Use synthetic data in issues, tests and benchmarks. Follow the [security policy](SECURITY.md) for suspected vulnerabilities.

## Build and test

The current Blood pin passed local tests on macOS arm64. Hosted CI for Linux x86-64 and arm64 is pending a push. Linux native CLI builds require Clang 16+. Linux WASM builds require Clang and LLD 19+. See [platform prerequisites](docs/platforms.md) for the native and WASM toolchains and the recorded Linux results. From the repository root, review [the bootstrap script](scripts/bootstrap.sh), then run

```sh
make bootstrap
./build/toolchain/bin/blood --version
make test
```

Bootstrap checks pinned SHA-256 digests and installs the pre-alpha Blood 0.0.25 compiler under `build/toolchain`. The test target runs check, lint, a native build, native tests, Python discovery and differential CLI checks.

- Run `make test-all` for the above plus C and Python bindings, both MCP backends, WebAssembly, the Node SDK and indexed history. Use `make test-mcp`, `make test-wasm` or `make test-node` for individual targets. The [embedding guide](docs/embedding.md) covers Node 22, LLVM 22 and LLD 22. Browser testing via `make test-playground` is separate.
- Run `make test-node-types` with TypeScript 6.0.3 to check the SDK declarations against ES2022 without DOM types.
- Run `make sanitize` for the Python suite against ASan and UBSan builds. `LLVM_PREFIX` defaults to `/opt/homebrew/opt/llvm@22` on macOS and `/usr` elsewhere. Override it for other LLVM installations. These builds exercise the diagnostic CLI. The native library is built separately.
- Report the exact host, toolchain, commands and any skipped or failing checks. See [recorded validation](docs/validation.md) for scope and limitations.

### Check file exchange between releases

With two trusted CLI builds, run `python3 tests/cross_version.py /path/to/v0.6.0/blooddb ./build/blooddb` from the repository root. This optional [compatibility check](docs/roadmap-and-open-questions.md#3-findings-and-remaining-questions) uses temporary format 2 databases. It does not download binaries or run during `make test-all`.

Each CLI takes a turn creating the file. The other writes to it, loads the first CLI's dump and compacts the restored file. Both readers check the branch and snapshot values and revisions on all three files. Dump/load must preserve the bytes. Compaction may change commit IDs.

## Submit a focused change

1. Describe the behavior and add a reproducer or regression test. Update the [contract](docs/semantics.md) and examples when behavior changes.
2. Follow [the engineering rules](AGENTS.md). Keep the engine in Blood and the codec free of I/O. Preserve checked bounds, file compatibility and explicit failure paths. Exercise interrupted writes and recovery for storage changes. Keep the Python oracle independent.
3. For performance claims, follow the [benchmark methodology](docs/benchmark-methodology.md). Record the commit, host, dataset, seed, toolchain, repetitions and durability mode. Match history and validation semantics, check normalized output hashes and retain unfavorable results. Distinguish process startup from engine work. Keep generated databases and private data out of patches.
