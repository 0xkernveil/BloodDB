# Blood Compiler Capability Audit & Stage B Runbook (27 Capabilities)

**Report status:** `PRE-RELEASE TEMPLATE` (Compiler not yet published as of **2026-12-13**)  
**Target release repo:** `https://github.com/anomalyco/blood`  
**Rule:** Treat all advertised Blood capabilities (including website claims and author posts about metaprogramming, zero-cost worktrees, semantic merging, and SQLite-stored content-addressable compiler code) as **UNVERIFIED** until tested against an officially released compiler binary/source.

---

## 1. Compiler Provenance & Environment (Fill Immediately After Release)

| Field | Value (To Fill in Stage B) |
|---|---|
| Inspection date (UTC) | `PENDING` |
| Official source URL / release tag | `PENDING` |
| Git commit SHA | `PENDING` |
| License verified | `PENDING` (placeholder repo is MIT as of 2026-12-13) |
| Compiler version (`blood --version` or actual CLI) | `PENDING` |
| Primary host | `macOS 26.6.2 (arm64, Apple M4, 16 GB RAM)` |
| Secondary Linux host | `PENDING` |
| Supply-chain inspection notes | Verify release source, build steps, checksums before running any binary or installer. |

---

## 2. Prioritized Capability Matrix (P0 / P1 / P2 — 27 Capabilities)

Allowed statuses: `VERIFIED` | `PARTIAL` | `UNAVAILABLE` | `UNKNOWN` (pre-release).

### P0 — Mandatory MVP Feasibility Blockers

| ID | Capability | Priority | Why BloodDB Needs It | Status | Probe / Verification Criteria | Impact if `PARTIAL`/`UNAVAILABLE` |
|---|---|---|---|---|---|---|
| C01 | **Native compilation & CLI runtime** | P0 | Single native binary (`arm64` macOS, Linux), argv, stdin/stdout/stderr, exit codes, `otool -L` deps | `UNKNOWN` | Compile hello-world + arg parser; measure stripped binary size & cold startup ms | Hard `NO-GO` blocker if broken. |
| C02 | **Binary data operations & fixed ints** | P0 | Little-endian `u16`/`u32`/`u64` framing, byte slices, checked arithmetic (overflow safety) | `UNKNOWN` | Round-trip encode/decode 40-byte record header + overflow check probe | Hard `NO-GO` blocker. |
| C03 | **Filesystem access (open/create/read/write)** | P0 | Creating, opening, appending, streaming `.bdb` and `.jsonl` files | `UNKNOWN` | Streaming read/write 10 MB file; measure RSS & short-write/EOF error handling | Hard `NO-GO` blocker. |
| C04 | **Random-access file I/O (seek/pread)** | P0 | O(1) point lookup (`get`) and backward `prev_offset` history walk without full scan | `UNKNOWN` | Seek to arbitrary offsets in 10 MB file, verify exact byte slice read | Hard `NO-GO` blocker for indexed storage. |
| C05 | **File synchronization (`fsync` / `F_FULLFSYNC` / dir sync)** | P0 | `durable` write mode guarantees on macOS APFS and Linux | `UNKNOWN` | Inspect stdlib syscall (`fsync` vs `fcntl(F_FULLFSYNC)`); verify error propagation | If absent → **`GO WITH LIMITATIONS`** (`buffered-only experimental prototype`, zero durability claims). |
| C06 | **Refinement types** | P0 | Compile-time bounds on offsets, lengths, non-overlapping slices, monotonic bounds | `UNKNOWN` | Must produce both **compile-pass** and **compile-fail** probes | Unproven invariants stay explicit runtime checks; document exact split. |
| C07 | **Typed effects (`needs` / `fails`)** | P0 | Statically prove `codec` performs zero `Fs`/`Clock`/`Net` I/O | `UNKNOWN` | **Compile-fail probe:** calling `Fs` inside pure `codec` must fail compilation | Fallback to module-level separation; document honestly. |
| C08 | **Effect handler substitution (`MemFs` / fault injection)** | P0 | Deterministic simulation testing (DST): inject `EIO`, short writes, sync errors at every boundary | `UNKNOWN` | **Compile-pass probe:** swap `SystemFs` with custom `FaultFs` handler, inject failure on Nth write | Fallback to trait/interface mock + temp-dir process-kill harness. |
| C09 | **Memory allocation model & zero-`unsafe` check** | P0 | Predictable RSS (no GC pauses), verify zero `unsafe` blocks in core and document TCB | `UNKNOWN` | Allocate/drop 100k records, check RSS stability; confirm no `unsafe` needed | Document any allocator/arena quirks & TCB boundary. |
| C10 | **Collections & hash maps (`HashMap` / `Vec` / sort)** | P0 | Primary index (`doc_id -> {latest_rev, offset, deleted}`), sorted deterministic `export` | `UNKNOWN` | Insert/lookup 100k string keys; measure build time, lookup ns, and bytes/entry RSS | If stdlib `HashMap` missing/slow, assess pure-Blood open-addressed map. |
| C11 | **Error handling** | P0 | Structured error propagation (`ERR_*`), zero panics on corrupt input, clean exit codes | `UNKNOWN` | Propagate errors across codec → storage → API → CLI stderr JSON | Ensure no silent panics/aborts on untrusted input. |
| C12 | **JSON processing (`std.json` + streaming)** | P0 | Validate JSON objects, UTF-8, numeric precision, reject non-objects, deep nesting & duplicate keys | `UNKNOWN` | Test `tests/fixtures/edge_cases.jsonl` & `corrupt_inputs.jsonl` (incl. `{"a":1,"a":2}`, depth 65, `NaN`, `1e400`, `\ud800`) | Wrap `std.json` with BloodDB validator if depth/duplicate-key/numeric checks are missing. |
| C18 | **File locking (`flock` / `fcntl`) & atomic rename/truncate** | **P0** *(promoted)* | Exclusive single-writer guard + safe `recover --output` / future atomic checkpoint swap | `UNKNOWN` | Test exclusive lock contention between two processes + atomic rename | If locking unavailable → document strictly single-process single-writer caveat before G1. |
| C19 | **CRC32C checksum (stdlib or pure-Blood)** | **P0** *(promoted)* | Mandatory v0 `header_crc32c` + `frame_crc32c` integrity checks + sequential open throughput | `UNKNOWN` | Verify CRC32C vector (`"123456789"` -> `0xe3069283`) + combined probe: sequential read 50 MB file + CRC32C + build 100k-key `HashMap` (measures P0 CLI open viability!) | Pure-Blood table/slice-by-8 CRC32C fallback if absent from stdlib. |

### P1 — Performance & Post-P0 Differentiators

| ID | Capability | Priority | Why BloodDB Cares | Status | Probe / Verification Criteria |
|---|---|---|---|---|---|
| C13 | **Metaprogramming / compile-time specialization** | P1 | Evaluate compile-time specialized decoders/extractors for embedded library API (post-CLI) | `UNKNOWN` | Test macro/comptime field extractor vs dynamic runtime path; measure real delta |
| C14 | **SIMD / vectorization** | P1 | Fast raw-byte JSON scanning (`bjq`-style), CRC32C throughput, and blocker check for conditional `v0.4+` local `f32` vector/embedding search | `UNKNOWN` | Test byte-scan / CRC32C on 10 MB buffer + `f32` dot-product / cosine-similarity benchmark (10k × 768-dim) to check auto-vectorization or explicit `simd` |
| C15 | **Memory mapping (`mmap`)** | P1 | Research-only evaluation for read-only scans; **not** used in P0 due to safety/SIGBUS semantics | `UNKNOWN` | Document existence & whether safe wrappers exist without `unsafe` |
| C16 | **Concurrency / threads** | P1 | Parallel JSONL validation or background checkpointing (P1/P2) | `UNKNOWN` | Check stdlib task/thread primitives (`Tasks` effect) |
| C17 | **FFI / C ABI export** | P1 | Future Python/Node/Rust embedded bindings once storage engine stabilizes | `UNKNOWN` | Check whether Blood compiles static/shared C-ABI libraries |
| C19b | **Cryptographic hashing (BLAKE3 / SHA-256)** | P1 | Post-MVP research only (e.g., optional P2 CAS) | `UNKNOWN` | Check stdlib crypto hash availability & MB/s |

### P1b — Page/CoW & Ownership Lifecycle Probes (Added per ADR-006 for `v0.2–v0.3`)

| ID | Capability | Priority | Why BloodDB Needs It (`v0.2` Paged Index / `v0.3` CoW) | Status | Probe / Verification Criteria |
|---|---|---|---|---|---|
| C21 | **Move/ownership non-reuse** | P1 | Prevent using a `WriteTxn` or page buffer after commit/consume | `UNKNOWN` | Compile-fail probe: calling method on moved `WriteTxn` must fail compilation |
| C22 | **Strict linear lifecycle ("must use")** | P1 | Prevent silently dropping an uncommitted `WriteTxn` without `commit()` or `abort()` | `UNKNOWN` | Compile-fail probe: leaving `WriteTxn` unhandled at scope exit / early error return (note: lexical ownership may enforce *at-most-once*, not *exactly-once*!) |
| C23 | **Static read-only capability (`ReadSnapshot`)** | P1 | Guarantee historical snapshot handles cannot invoke mutating methods at compile time | `UNKNOWN` | Compile-fail probe: invoking `put`/`delete` on `ReadSnapshot` fails typecheck |
| C24 | **Buffer / page slice lifetimes** | P1 | Ensure a zero-copy slice into a 4 KiB `Page` buffer cannot outlive its backing buffer | `UNKNOWN` | Compile-fail probe: returning slice past page scope |
| C25 | **Page-slot refinement proofs** | P1 | Prove `offset + len <= 4096` and binary-search bounds inside fixed 4 KiB index pages | `UNKNOWN` | Compile-pass + compile-fail probes on fixed `[u8; 4096]` page accessor |
| C26 | **Value semantics & hidden copies** | P1 | Confirm passing a 4 KiB `Page` or large JSON payload does not silently memcpy on every call | `UNKNOWN` | Inspect compiler IR / benchmark pass-by-borrow vs pass-by-value on 4 KiB & 1 MiB buffers |
| C27 | **Node / generic ergonomics** | P1 | Assess whether variable-length key/descriptor B+tree nodes are clean to express (or prefer concrete types) | `UNKNOWN` | Prototype minimal fixed-4 KiB sorted page with binary search |

### P2 — Long-Term Ecosystem

| ID | Capability | Priority | Why BloodDB Cares | Status | Probe / Verification Criteria |
|---|---|---|---|---|---|
| C20 | **WebAssembly (WASM) target** | P2 | Browser/in-memory demo playground using `MemFs` effect handler! | `UNKNOWN` | Compile pure `codec` + `MemFs` engine to WASM; record `.wasm` size |

---

## 3. Stage B Execution Order (Release Day Fast-Track)

1. **Supply-chain & docs check (10 min):** Verify `anomalyco/blood` release tag, commit SHA, `LICENSE`, install instructions; record in Section 1.
2. **Probe 01 — CLI & Binary (`C01, C09, C11`):** Build minimal CLI, check `otool -L`, binary size, startup latency.
3. **Probe 02 — Codec, I/O, Sync, Locking, Collections, JSON, CRC32C (`C02–C05, C10, C12, C18, C19`):** Verify 40B header framing, seek/pread, `fsync`/`F_FULLFSYNC`, file locks, 100k `HashMap` RSS, JSON validation edge cases, and combined `50 MB sequential read + CRC32C + HashMap` timing.
4. **Probe 03 — Blood-Specific Guarantees (`C06–C08, C21–C27`):** Compile-pass + compile-fail refinement, ownership/linearity, and effect probes, plus deterministic `FaultFs` handler failing on write #1..N.
5. **Probe 04 — P1/P2 Reconnaissance (`C13–C17, C20`):** Quick documentation check for metaprogramming, SIMD, FFI, WASM.
6. **Lock Dual Gate G1 Decision:** Record independent verdicts for `Append-Only Core (v0.1)` and `Page/CoW Index (v0.2–v0.3)` below before writing `src/`.

---

## 4. Recorded Gate G1 Decisions (Two Independent Verdicts)

- **Verdict A — `v0.1` Append-Only Value Log Core (`C01–C12, C18–C19`):** `PENDING (awaiting public Blood compiler release)`
- **Verdict B — `v0.2–v0.3` Paged / CoW Index & Ownership Guarantees (`C21–C27`):** `PENDING`
- **Date:** `PENDING`
- **Scope Adjustments / Limitations:** `PENDING`
