# Building BloodDB on macOS and Linux

The [Blood 0.0.19 release](https://github.com/anomalyco/blood/releases/tag/v0.0.19) provides three host compilers. A compiler download, a successful link and a passing native test suite are separate checks.

| Host | [Upstream prerequisites](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/README.md#get-started) | BloodDB v0.5.0 evidence |
| --- | --- | --- |
| macOS arm64 | macOS 15+ and Xcode Command Line Tools | Local bootstrap and full tests on macOS 26.6.2 arm64, APFS |
| Linux x86_64 | glibc 2.27+, Clang 16+, Haswell or Zen or newer | [Native PR #1 suite](validation.md) on Arch / Omarchy, btrfs. Full integration CI pending |
| Linux aarch64 | glibc 2.27+, Clang 16+, Graviton2 or Raspberry Pi 5 or newer | Archive verified and ELF cross-link checked. Native tests pending |

Use a trusted checkout on a local filesystem. Install Make, curl, tar, gzip, SHA-256 tools and Python 3 (3.13 in CI). The WASM build also needs a wasm-capable Clang and `wasm-ld`. Use Node 22 for the JS tests.

## Inspect the compiler before installing

From the checkout root, read [bootstrap.sh](../scripts/bootstrap.sh) and the [pinned installer](https://raw.githubusercontent.com/anomalyco/blood/2d107f137191b2c89b36998034017627a48fbf34/tools/install/install.sh). These commands print digests and locations without downloading or installing anything.

```sh
sh scripts/bootstrap.sh --print macos-arm64
sh scripts/bootstrap.sh --print linux-x86_64
sh scripts/bootstrap.sh --print linux-arm64
```

`make bootstrap` selects the local host with `uname -sm`. It checks the installer, [SHA256SUMS.txt](https://github.com/anomalyco/blood/releases/download/v0.0.19/SHA256SUMS.txt), the selected archive against both the manifest and a local pin, then the installed compiler before running `--version`. The binary pins were measured on the `blood` files extracted from the verified archives. Cached downloads in `build/` are rechecked. If one fails, investigate and remove the bad cached file before trying again. Keep the checkout and toolchain directory private to trusted users.

For a clean reinstall, run `rm -rf build/toolchain && make bootstrap` from the checkout root. This deletes the local toolchain and rechecks the cached downloads.

## Run locally

On Apple Silicon, install Xcode Command Line Tools first. For WASM, use `brew install llvm@22 lld@22`. The build looks under `/opt/homebrew/opt` by default.

On Ubuntu 24.04, the native CI jobs use these additional packages and environment variables. Install Node 22 separately.

```sh
sudo apt-get update
sudo apt-get install -y build-essential ca-certificates curl python3 clang-18 llvm-18 lld-18
export LLVM_PREFIX=/usr/lib/llvm-18
export PATH="$LLVM_PREFIX/bin:$PATH"
export BLOOD_WASM_LD="$LLVM_PREFIX/bin/wasm-ld"
export CC=clang-18
```

Then on either host, run the following from the repository root.

```sh
make bootstrap
make build bindings
make test-all
```

The CLI and C library each use a fresh compiler store. `make bindings` emits `build/blooddb.h`, `build/libblooddb.a` and either `build/libblooddb.dylib` or `build/libblooddb.so`. The Python adapter selects that host library. For a Linux static link, place system libraries after the archive, as in [the C smoke test](../scripts/test-bindings.sh).

```sh
cc -std=c11 -Ibuild tests/embedded.c build/libblooddb.a -pthread -ldl -lm -o build/client
```

## What was checked

- Both Linux compiler archives matched the published sums. In a separate build on macOS, Blood 0.0.19 targeted `x86_64-unknown-linux-gnu` and `aarch64-unknown-linux-gnu`. Clang and LLD 22 used glibc 2.35 link inputs from Zig's cross toolchain. Each CLI, shared library and C client (linked both ways) had the expected ELF machine type. Each archive held 57 target objects. Both shared libraries exported `blooddb_exec`, `blood_thread_enter`, `blood_thread_leave` and `blood_last_trap_code`. This check did not run any Linux executable. Zig is unnecessary for native builds.
- BloodDB requests nonblocking shared or exclusive locks, stable file syncs and directory syncs through Blood's filesystem API. The pinned [standard library](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/std/sys/fs/os.blood#L793-L841) maps a stable file sync to `fsync` on Linux and `F_FULLFSYNC` with an unsupported-operation fallback on macOS. Linux `fdatasync` belongs to the separate ordered mode. The audit required no change to the on-disk format or sync policy. This is source-level evidence. On Linux x86-64, PR #1 also traced a durable write with one exclusive lock and two file syncs. Physical power loss, remote filesystems and Linux arm64 runtime behavior remain unverified.
- [CI](../.github/workflows/ci.yml) checks the architecture before running the native suite on each host. Hosted results for the integrated release are pending. The [Pages workflow](../.github/workflows/pages.yml) rebuilds the offline demo, runs `make test-wasm` and uploads only the generated `index.html`. Publishing requires the owner to select **Settings → Pages → GitHub Actions**. Deployment is restricted to `main`, on relevant pushes or a manual run.
