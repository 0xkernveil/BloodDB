# Stage B • 2026-12-22 • Blood 0.0.19

**G1-A / append-only core — GO WITH LIMITATIONS** on Apple M4, macOS 26.6.2 arm64, Apple clang 17.0.0. Use a single local file, advisory shared / exclusive locks, explicit buffered or Stable sync, strict application validation and checked offsets. Do not promise power-loss survival or portability. No Linux, Windows or network volume claims.

**G1-B / paged index and CoW — GO WITH LIMITATIONS** for experiments. The compiler rejected the eight negative cases below and a guarded 4 KiB search passed. This does not prove variable-size slot safety, the absence of compiler bugs, a crash-safe root switch or a correct commit DAG. Keep runtime checks and the linear v0 format. Branches remain out of v0.1.

## Follow-up on 2026-12-23 with Blood 0.0.19

These checks extend the dated Stage B table below. Its initial outcomes remain visible for provenance.

| Capability | New evidence on this Mac |
| --- | --- |
| C14 | Verified arm64 four-lane operations in [the product kernel](../src/vector_math.blood) using the compiled [probe](vector-probe/main.blood). [Full file search](../benchmarks/results/v041.md) also passed the opt-in budget. |
| C17 | `make test-bindings` compiled a generated C header, a static archive and a dylib. A [C caller](../tests/embedded.c) linked against each library and produced independently verified databases. [Python ctypes](../tests/ffi_smoke.py) accessed independent files on four threads. |
| C20 | `make test-wasm` compiled the same core with LLVM 22 and wasm-ld and tested native interchange in [Node](../tests/wasm.mjs). `make test-playground` exercised the standalone HTML in Chrome. The stock MemFs/Capture path still depended on a pthread symbol. A [dedicated Blood service](../bindings/blood/memory.blood) uses six host hooks instead. This verifies that adapter only. |

[The verification record](../docs/validation.md) covers publication failure tests and compatibility. Compiler probes and host checks do not certify another target, ABI version or physical storage device.

## Provenance and reproduction

[Official pre-alpha release](https://github.com/anomalyco/blood/releases/tag/v0.0.19), MIT, public tag v0.0.19. GitHub release digest and SHA256SUMS.txt matched the macOS arm64 archive before installation. The public source commit and the private CI binary's self-reported build ID differ. This is archive verification, not a reproducible build attestation.

    git rev-parse v0.0.19
    2d107f137191b2c89b36998034017627a48fbf34
    shasum -a 256 blood-0.0.19-macos-arm64.tar.gz
    7cbb55dae59d7224e2d1fb1c6a204a4d360105c258f7a8a0e463637ced922128
    shasum -a 256 build/toolchain/bin/blood
    32d3a8daea9302f9bef714a485a422583c6639af40398ab4aebd96c79e736ca8
    blood --version
    blood 0.0.19 (#54f5e63e, store vintage #c0ae8ad1)
    export PATH="$PWD/build/toolchain/bin:$PATH"
    python3 research/probes/run.py

See [runtime probe](probes/src/main.blood), [tests](probes/src/core_tests.blood), [driver and negative cases](probes/run.py) and [captured output](probes/macos-arm64.txt). Numbers below are individual feasibility observations on synthetic data. They are not database performance results.

## Findings

| ID | Status | Evidence and scope |
|---|---|---|
| C01 | VERIFIED | arm64 CLI, argv, stdin echo, stderr and exit 7. Only libSystem via otool. 350,963 bytes as built. First launch 171 ms, warm median 2.00 ms including Python spawn. |
| C02 | VERIFIED | 40-byte little-endian header round trip, checked u64 overflow, CRC over fixed prefix. |
| C03 | VERIFIED | 100 × 100,000-byte writes, size and short EOF assertions, 1,769,472 B peak RSS. Short-success injection belongs in Stage C. |
| C04 | VERIFIED | read_at straddled a chunk boundary at 7,399,999 and returned 1 then 0 at EOF. |
| C05 | VERIFIED | File Stable and sync_dir_os succeeded. FailSync propagated EIO. [Darwin implementation](https://github.com/anomalyco/blood/blob/v0.0.19/std/sys/fs/os.blood#L773-L810) tries F_FULLFSYNC, falls back to fsync on EINVAL/ENOTSUP. Per-call fallback is not observable through Fs. |
| C06 | PARTIAL | Guarded offset accepted. Unchecked implicit refinement refused with type_mismatch. General requires clauses can still trap at runtime. |
| C07 | VERIFIED | Direct Fs call without permission rejected with service_wiring. Keep the codec free of host effects. |
| C08 | VERIFIED | Custom wrapping layer failed sync. SimDisk + SimFs injected EIO on each of four writes and sync, checking exact prefix sizes. |
| C09 | PARTIAL | Three 100k map lifetimes in one process. Peak 13,631,488 B. No application unsafe or FFI required. No claim of leak freedom. Trusted dependencies include compiler, std, Clang and system runtime. |
| C10 | VERIFIED | Map of 100k short string keys, pass 3 build 2.16 ms, lookup 5.62 ns/key. ~122 B/key by process peak delta vs empty, including allocator slack across passes. Production index may cost more. |
| C11 | PARTIAL | Host lock failure propagated through handler to structured stderr and exit 1. Full error schema covered by Stage C. |
| C12 | PARTIAL | Default Cursor accepted all 5 edge lines but also duplicate keys, overflow, unpaired surrogate, depth 65, non-objects. Use Pull with Reject plus explicit key, depth, lexical and numeric rules. |
| C13 | PARTIAL | Derived Json decoder passed. No specialization speedup claimed. |
| C14 | PARTIAL | 10 MB CRC32C 1.45 ms. Scalar source 10k × 768 f32 cosine scan 4.11 ms, whole process peak 32,407,552 B. No SIMD proof or AI-memory decision. |
| C15 | PARTIAL | Source exposes linear ReadMap via Fs.mmap_ro_fd. No P0 mmap due to concurrent truncation hazards. |
| C16 | PARTIAL | Deterministic task join passed. No parallel writer. |
| C17 | PARTIAL | blood build --emit staticlib -o ../../build/probe.a succeeded in probes. Foreign consumer untested. |
| C18 | VERIFIED | Separate process lock denied, then acquired after release. Truncate and rename succeeded. Atomicity semantics depend on OS and filesystem. |
| C19 | VERIFIED | Castagnoli 123456789 → 0xe3069283. 50,000,000 bytes read + 100k frame CRCs + 100k synthetic keys in 12.81 ms, warm file cache, no JSON or chain verification. |
| C19b | VERIFIED | std SHA-256 and BLAKE3 available, 10 MB in 3.44 / 2.93 ms. Pre-alpha, unaudited, unused in v0. |
| C20 | UNAVAILABLE | blood build --target wasm32-unknown-unknown reached the linker but wasm-ld was absent. Browser demo deferred. |
| C21 | VERIFIED | use_after_move on a consumed linear transaction. |
| C22 | VERIFIED | linear_not_consumed at scope exit and on early failure. |
| C23 | VERIFIED | cannot_mutate_immutable_borrow on a read handle. Still use distinct reader/writer types for future snapshots. |
| C24 | VERIFIED | view_escapes returning a view into local page storage. |
| C25 | PARTIAL | contract_violation_static on a literal index of 4096. Guarded dynamic page lookup passed. Check offset + length at runtime. |
| C26 | PARTIAL | 1024 borrowed samples vs explicit clones of 4 KiB / 1 MiB buffers. Clone loop 49 µs / 14.4 ms, borrow loop under 1 µs in this optimized build. Not a general ABI guarantee. |
| C27 | PARTIAL | Concrete 4 KiB sorted page binary search passed. Variable keys, splits and generic nodes still need prototyping. |
