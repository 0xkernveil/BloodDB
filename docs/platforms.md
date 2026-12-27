# Building BloodDB on macOS and Linux

The [Blood 0.0.23 release](https://github.com/anomalyco/blood/releases/tag/v0.0.23) includes the three Unix compiler archives supported by bootstrap. A compiler download, a successful link and a passing native test suite are separate checks.

| Host | [Upstream prerequisites](https://github.com/anomalyco/blood/blob/f3fc22cb0beab5bef698feaf274a7d472deb61af/README.md#get-started) | BloodDB v0.6.0 evidence |
| --- | --- | --- |
| macOS arm64 | macOS 15+ and Xcode Command Line Tools | Local bootstrap and full tests on macOS 26.6.2 arm64, APFS |
| Linux x86_64 | glibc 2.27+, Clang 16+, Haswell or Zen or newer | Local suite on post-`v0.6.0` `main` commit `c44d782` (`blooddb 0.6.0`, Blood 0.0.22) on Ubuntu 24.04.5, plus hosted [Linux x86_64 CI](https://github.com/0xkernveil/BloodDB/actions/runs/51806643875/job/160161876795). See [validation](validation.md) |
| Linux aarch64 | glibc 2.27+, Clang 16+, Graviton2 or Raspberry Pi 5 or newer | Hosted [Linux ARM64 CI](https://github.com/0xkernveil/BloodDB/actions/runs/51806643875/job/160161876491) passed `make test-node-types` and `make test-all` at post-`v0.6.0` `main` commit `c44d782`. `make sanitize` was not yet enabled. No local arm64 run is recorded here |

Use a trusted checkout on a local filesystem. Install Make, curl, tar, gzip, SHA-256 tools and Python 3 (3.13 in CI). On Linux, native CLI builds require Clang 16+. WASM builds require Clang and LLD 19+ with `wasm-ld`. Clang 18 cannot parse the `getelementptr nuw` instruction emitted by Blood 0.0.19. Use Node 22 for the JS tests.

The [v0.8.0-dev verification record](validation.md) covers macOS arm64. The Linux results in the table apply to their listed revisions.

## Inspect the compiler before installing

From the checkout root, read [bootstrap.sh](../scripts/bootstrap.sh) and the [pinned installer](https://raw.githubusercontent.com/anomalyco/blood/f3fc22cb0beab5bef698feaf274a7d472deb61af/tools/install/install.sh). These commands print digests and locations without downloading or installing anything.

```sh
sh scripts/bootstrap.sh --print macos-arm64
sh scripts/bootstrap.sh --print linux-x86_64
sh scripts/bootstrap.sh --print linux-arm64
```

`make bootstrap` selects the local host with `uname -sm`. It checks the installer, [SHA256SUMS.txt](https://github.com/anomalyco/blood/releases/download/v0.0.23/SHA256SUMS.txt), the selected archive against both the manifest and a local pin, then the installed compiler before running `--version`. The binary pins were measured on the `blood` files extracted from the verified archives. Cached downloads in `build/v0.0.23/` are rechecked. If one fails, investigate and remove the bad cached file before trying again. Keep the checkout and toolchain directory private to trusted users.

For a clean reinstall, run `rm -rf build/toolchain && make bootstrap` from the checkout root. This deletes the local toolchain and rechecks the cached downloads.

## Run locally

On Apple Silicon, install Xcode Command Line Tools first. For WASM, use `brew install llvm@22 lld@22`. The build looks under `/opt/homebrew/opt` by default.

On Ubuntu 24.04, use the standard repositories with updates enabled. CI prefers version 20 when all three packages are available and otherwise uses 19. Install Node 22 separately.

```sh
sudo apt-get update
ver=20
for pkg in clang llvm lld; do
  if ! apt-cache show --no-all-versions "$pkg-20" >/dev/null 2>&1; then
    ver=19
    break
  fi
done
sudo apt-get install -y build-essential ca-certificates curl python3 "clang-$ver" "llvm-$ver" "lld-$ver"
export LLVM_PREFIX="/usr/lib/llvm-$ver"
export PATH="$LLVM_PREFIX/bin:$PATH"
export BLOOD_WASM_LD="$LLVM_PREFIX/bin/wasm-ld"
export CC="clang-$ver"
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

The v0.0.23 tag resolves to `f3fc22cb0beab5bef698feaf274a7d472deb61af`. All three archive SHA-256 values matched the release manifest. The installer and manifest digests and each extracted compiler digest are in the bootstrap script. The manifest also lists Windows. This project has no Windows bootstrap target. Native Linux x86_64 execution of post-`v0.6.0` `main` commit `c44d782` on Blood 0.0.22 is recorded in [validation](validation.md). Linux arm64 has hosted CI evidence only.

### Earlier platform evidence

- Both Linux compiler archives matched the published sums. In a separate build on macOS, Blood 0.0.19 targeted `x86_64-unknown-linux-gnu` and `aarch64-unknown-linux-gnu`. Clang and LLD 22 used glibc 2.35 link inputs from Zig's cross toolchain. Each CLI, shared library and C client (linked both ways) had the expected ELF machine type. Each archive held 57 target objects. Both shared libraries exported `blooddb_exec`, `blood_thread_enter`, `blood_thread_leave` and `blood_last_trap_code`. This check did not run any Linux executable. Zig is unnecessary for native builds.
- BloodDB requests nonblocking shared or exclusive locks, stable file syncs and directory syncs through Blood's filesystem API. The previously audited [Blood 0.0.19 standard library](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/std/sys/fs/os.blood#L793-L841) maps a stable file sync to `fsync` on Linux and `F_FULLFSYNC` with an unsupported-operation fallback on macOS. Linux `fdatasync` belongs to the separate ordered mode. The audit required no change to the on-disk format or sync policy. This is source-level evidence. On Linux x86-64, PR #1 also traced a durable write with one exclusive lock and two file syncs. Physical power loss and remote filesystems remain unverified.
- In the [earlier Linux CI run](https://github.com/0xkernveil/BloodDB/actions/runs/51519682141), x86-64 and arm64 passed the native, Python and differential checks before the Clang 18 WASM failure. Later hosted runs with Clang and LLD 20 are listed below.

### Hosted CI

On post-`v0.6.0` `main` commit `c44d782`, [Linux x86_64](https://github.com/0xkernveil/BloodDB/actions/runs/51806643875/job/160161876795) and [Linux ARM64](https://github.com/0xkernveil/BloodDB/actions/runs/51806643875/job/160161876491) passed `make test-node-types` and `make test-all`. The same [workflow run](https://github.com/0xkernveil/BloodDB/actions/runs/51806643875) cancelled the macOS arm64 job, so that run is not a three-host pass. The [v0.6.0 preparation run](https://github.com/0xkernveil/BloodDB/actions/runs/51654245872) and the [get-many pull request run](https://github.com/0xkernveil/BloodDB/actions/runs/51773143995) passed on macOS arm64 and both Linux hosts. Those hosted jobs ran `make test-node-types` and `make test-all`. `make sanitize` was not yet enabled in hosted CI on those runs.

### Current workflows

[CI](../.github/workflows/ci.yml) checks the architecture before running the native suite on each host. Linux jobs also run `make sanitize` with `LLVM_PREFIX` exported from the installed LLVM 20 or 19 toolchain. The [Pages workflow](../.github/workflows/pages.yml) rebuilds the offline demo, runs `make test-wasm` and uploads only the generated `index.html`. Publishing requires the owner to select **Settings → Pages → GitHub Actions**. Deployment is restricted to `main`, on relevant pushes or a manual run.
