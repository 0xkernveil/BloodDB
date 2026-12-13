# Blood Compiler Capability Spike Report & Runbook (Stage B)

**Report status:** `PRE-RELEASE TEMPLATE` (Compiler not yet published as of **2026-12-13**)  
**Target release repo:** `https://github.com/anomalyco/blood`  
**Rule:** Do **not** fill in `VERIFIED` or write Blood product code in `src/` until an official compiler release is inspected, installed safely, and tested with real commands recorded below.

---

## 1. Compiler Provenance & Environment (Fill Immediately After Release)

| Field | Value (To Fill in Stage B) |
|---|---|
| Inspection date (UTC) | `PENDING` |
| Official source URL / release tag | `PENDING` |
| Git commit SHA | `PENDING` |
| License verified | `PENDING` (placeholder repo is MIT as of 2026-12-13) |
| Compiler binary version (`blood --version` or actual command) | `PENDING` |
| Host OS / Hardware | `macOS 26.6.2 (arm64, Apple M4, 16 GB RAM)` |
| Secondary Linux test host (optional) | `PENDING` |
| Supply-chain verification notes | Inspect installer/tarball origin, release signature/checksum, build instructions before execution. |

---

## 2. Capability Matrix (All 11 Required Primitives)

Statuses allowed:
- `VERIFIED` — compiled and executed minimal probe with expected output.
- `PARTIAL` — exists with documented caveats/limitations that constrain BloodDB design.
- `UNAVAILABLE` — missing or unusable in current release.
- `UNKNOWN` — not yet tested (pre-release state).

| # | Capability | Why BloodDB Needs It | Pre-Release Hints (UNVERIFIED — From Public Site) | Status | Probe File / Test Result | Impact on v0 Design |
|---|---|---|---|---|---|---|
| C1 | **Byte buffers & fixed-width integers** | Little-endian binary framing, offsets (`u64`), lengths (`u32`), checked arithmetic | Website mentions bounds/overflow check elimination, `u8`/`simd.load` snippets | `UNKNOWN` | `PENDING` | Determines codec layout and checked-offset helpers. |
| C2 | **JSON parser & serializer** | Validating document objects, UTF-8, nesting limits, duplicate keys, numeric fidelity | `bjq` page mentions `std.json.Value` and `std.json.put_str` | `UNKNOWN` | `PENDING` | If `std.json` lacks depth limits or duplicate-key policy, add BloodDB validation wrapper. |
| C3 | **File I/O (open/read/write/seek/append)** | Single-file append-only log, random offset reads, short-write & EOF handling | Website demo mentions `Fs` effect (`SystemFs` / `MemFs`) | `UNKNOWN` | `PENDING` | Mandatory blocker for native storage engine. |
| C4 | **Durable sync (`fsync` / `F_FULLFSYNC` / dir sync)** | `durable` write mode guarantees on macOS APFS and Linux | Website demo mentions `fsync` in WAL fault animation | `UNKNOWN` | `PENDING` | **If `UNAVAILABLE`:** restrict MVP strictly to `buffered-only experimental prototype`; do NOT claim crash durability. |
| C5 | **Truncate, atomic rename, file locking** | Explicit repair/backup, atomic checkpoint swap (P1), single-writer guard | Website demo mentions `rename` | `UNKNOWN` | `PENDING` | **If locking `UNAVAILABLE`:** document single-process single-writer constraint explicitly. |
| C6 | **Collections & sorting (`HashMap` / `Vec` / `BTree`)** | Primary index (`doc_id -> latest_rev, offset, deleted`), history arrays, export ordering | `bjq` snippet shows `std.Vec<T>` | `UNKNOWN` | `PENDING` | Measure memory per key at 100k and 1M keys; verify O(1) or O(log N) lookup. |
| C7 | **Refinement types** | Compile-time bounds on record headers, slice lengths, non-empty IDs, monotonic bounds | Website claims refinement types eliminate redundant bounds/overflow checks | `UNKNOWN` | `PENDING` | Must produce both **compile-pass** AND **compile-fail** probes. Any unproven invariant stays a runtime check. |
| C8 | **Typed effects (`needs` / `fails`)** | Keep `codec` pure (no `Fs`/`Clock`); inject `MemFs` + `EIO`/short-write faults in tests | Website shows `save_note needs { Fs, Clock }` and `Net` compile error | `UNKNOWN` | `PENDING` | Huge differentiator if custom `Fs` handler enables deterministic fault-injection without temp dirs. |
| C9 | **Hash / Checksum (CRC32C / CRC32 / XXH3 / BLAKE3)** | Per-record accidental corruption detection | Unknown whether stdlib includes CRC32/hash | `UNKNOWN` | `PENDING` | If absent from stdlib, implement pure-Blood CRC32C (Castagnoli) or CRC32 with RFC/golden test vectors. |
| C10 | **CLI args, stdin/stdout/stderr, exit codes** | P0 CLI (`init`, `put`, `get`, `history`, `delete`, `restore`, `import`, `export`) | 5 native CLIs (`bgrep`, `bjq`, etc.) already exist in Blood | `UNKNOWN` | `PENDING` | Verify streaming stdin/file reads for large JSONL without loading full file into RAM. |
| C11 | **FFI / C ABI / Library export / WASM** | Future embedded library bindings (post-MVP) | Website claims native + WASM compilation | `UNKNOWN` | `PENDING` | Non-blocking for P0 CLI; record status for roadmap only. |

---

## 3. Stage B Execution Checklist (Run in Order on Release Day)

1. **Inspect upstream before installing**
   - Read `anomalyco/blood` release notes, commit history, `LICENSE`, and compiler build/install instructions.
   - Verify release artifacts/checksums. Record exact tag + SHA in Section 1.
2. **Build hello-world & minimal CLI (`probes/01_cli`)**
   - Verify compile speed, binary size (stripped vs unstripped), exit codes, stdout/stderr separation, `otool -L` dynamic library dependencies on macOS arm64.
3. **Run C1–C6 storage primitives probe (`probes/02_io_json`)**
   - Little-endian encode/decode of `u32`/`u64`, checked addition overflow behavior.
   - Open/create file, write bytes, seek to arbitrary offset, read exact slice, detect EOF & short read.
   - Check whether `fsync` / `sync_all` / macOS `F_FULLFSYNC` exists and how errors surface.
   - Parse valid JSON object, reject array/scalar/invalid UTF-8, check behavior on duplicate keys (`{"a":1,"a":2}`), large integers (`9007199254740993`), deep nesting (200 levels).
   - Benchmark inserting 100k string keys into stdlib map and measure RSS.
4. **Run C7–C8 language-guarantee probes (`probes/03_effects_refinements`)**
   - **Compile-fail test 1 (Effects):** Function without `Fs` in `needs` tries to read/write file → verify compiler rejects it.
   - **Compile-pass test 2 (Effects):** Custom in-memory `Fs` handler injects `EIO` / short write on Nth write call → verify deterministic failure recovery test.
   - **Compile-fail test 3 (Refinements):** Out-of-bounds offset/length without proof → verify compiler rejects or requires explicit check.
   - **Zero-`unsafe` check:** Confirm compiler flag/syntax has no `unsafe` escape hatch in probe and document trusted computing base (compiler, runtime, stdlib).
5. **Run C9 checksum probe (`probes/04_checksum`)**
   - Check stdlib checksum modules; if missing, benchmark a pure-Blood CRC32C implementation on a 10 MB buffer and verify against standard test vector (`"123456789"` → `0xe3069283` for CRC32C, `0xcbf43926` for IEEE CRC32).

---

## 4. Gate G1 Decision Matrix (Complete at End of Stage B)

Check exactly one verdict after running probes C1–C11:

- [ ] **GO (Full P0):** C1, C2, C3, C4, C6, C9 (stdlib or pure-Blood), C10 verified. Proceed directly to lock `docs/file-format.md` v0 and implement vertical slice with both `buffered` and `durable` modes.
- [ ] **GO WITH LIMITATIONS (Scoped P0):** C1, C2, C3, C6, C10 verified, but one or more of C4 (durable sync), C5 (file locking), C7 (refinement proofs), or C8 (custom `Fs` handlers) is `PARTIAL` or `UNAVAILABLE`. Document explicit scope cuts in `docs/durability.md` and `README.md` before writing `src/`.
- [ ] **NO-GO (Blocked Upstream):** C1, C3 (basic file read/write/seek), or C10 (CLI/file streaming) is `UNAVAILABLE` or fundamentally broken. Do **not** substitute SQLite/Rust/C behind the scenes; file clean upstream issue(s) to `anomalyco/blood` and pause implementation.

### Recorded G1 Decision
- **Decision:** `PENDING (Stage B not yet started)`
- **Date:** `PENDING`
- **Rationale & Scope Adjustments:** `PENDING`
