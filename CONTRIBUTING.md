# Contributing to BloodDB

BloodDB v0.4.1 is experimental and [MIT licensed](LICENSE). Use synthetic data in issues, tests and benchmarks. Follow the [security policy](SECURITY.md) for suspected vulnerabilities.

## Build and test

The tested hosts are macOS arm64 and Linux x86-64. On macOS install the Xcode command line tools; on Linux install Python 3, make, curl, clang 16+ and glibc 2.27+. WASM also needs lld (`wasm-ld`) and Node. From the repository root, review [the bootstrap script](scripts/bootstrap.sh), then run

```sh
make bootstrap
./build/toolchain/bin/blood --version
make test
```

Bootstrap checks pinned SHA-256 digests and installs the pre-alpha Blood 0.0.19 compiler under `build/toolchain`. The test target runs check, lint, a native build, native tests, Python discovery and differential CLI checks.

- Run `make test-all` for the above plus C and Python bindings, WebAssembly and indexed history. The [embedding guide](docs/embedding.md) covers Node 22, LLVM 22 and LLD 22. Browser testing via `make test-playground` is separate.
- `make bindings` writes `build/blooddb.h`, `build/libblooddb.a` and `build/libblooddb.dylib` on macOS or `build/libblooddb.so` on Linux. The Python client picks the right library.
- Run `make sanitize` for the Python suite against ASan and UBSan builds. `LLVM_PREFIX` defaults to `/opt/homebrew/opt/llvm@22` on macOS and `/usr` elsewhere; set it for your LLVM 22 installation if needed. Blood 0.0.19 limits UBSan coverage to C and Objective-C sources.
- Report the exact host, toolchain, commands and any skipped or failing checks. See [recorded validation](docs/validation.md) for scope and limitations.

## Submit a focused change

1. Describe the behavior and add a reproducer or regression test. Update the [contract](docs/semantics.md) and examples when behavior changes.
2. Follow [the engineering rules](AGENTS.md). Keep the engine in Blood and the codec free of I/O. Preserve checked bounds, file compatibility and explicit failure paths. Exercise interrupted writes and recovery for storage changes. Keep the Python oracle independent.
3. For performance claims, follow the [benchmark methodology](docs/benchmark-methodology.md). Record the commit, host, dataset, seed, toolchain, repetitions and durability mode. Match history and validation semantics, check normalized output hashes and retain unfavorable results. Distinguish process startup from engine work. Keep generated databases and private data out of patches.
