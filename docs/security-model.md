# BloodDB Security Model & Verifiable Safety Boundaries

**Status:** Stage A Security Specification  
**Date:** 2026-12-13  

---

## 1. Threat Model (P0)

### In-Scope Threats
BloodDB is designed to fail safely and predictably when confronted with:
1. **Untrusted or malformed JSON inputs:** invalid UTF-8, syntax errors, non-object top-level values, duplicate keys, deep nesting bombs (`depth > 64`), oversized payloads (`> 16 MiB`), oversized/control-char document IDs.
2. **Corrupted or untrusted `.bdb` files:** truncated headers, garbage `magic`, unknown format versions, corrupted length fields attempting out-of-bounds reads or giant heap allocations, cyclic or forward `prev_offset` pointers, silent bit-rot caught by checksums, torn tails from interrupted writes.
3. **Storage & I/O faults:** `EIO`, `ENOSPC`, short reads, short writes, unexpected EOF, permission errors.
4. **Local API/CLI misuse:** invalid revision numbers (`0`, negative, `> latest_rev`), deleting non-existent IDs, accidental secret leakage in error logs (never echo full document bodies into stderr diagnostics).

### Out-of-Scope Threats (Explicit Non-Guarantees)
BloodDB P0 is **not** a security boundary against:
- Local attackers or privileged processes with read/write access to the `.bdb` file on disk.
- Adversarial file modification / forgery: **CRC32C/CRC32 checksums detect accidental corruption, NOT malicious tampering** (an attacker with disk write access can rewrite payloads and recompute checksums).
- Confidentiality at rest: **no encryption** in P0.
- Physical data erasure / GDPR right-to-be-forgotten: **`delete` appends a tombstone and preserves all prior revisions in the log.** Do not store secrets expecting `delete` to scrub them from disk.
- Network exposure: BloodDB has no network server or remote protocol.

Do **not** market BloodDB as "tamper-proof", "encrypted", "GDPR-compliant erasure", "zero-CVE", or "formally verified end-to-end".

---

## 2. Safety Invariants: Compile-Time Targets vs. Runtime Checks

During **Stage B (Capability Spike)**, we will test which invariants Blood's refinement types and typed effects genuinely enforce at compile time, and keep explicit runtime checks for everything else.

| Invariant | Target Mechanism in Blood | Fallback if Unprovable at Compile Time | Verification Method |
|---|---|---|---|
| **No I/O in `codec` layer** | Typed effects: `codec` functions declare NO `Fs` / `Clock` / `Net` in `needs` | Architectural review + module isolation | **Compile-fail test:** attempting file access in `codec` must fail compilation. |
| **Safe buffer slicing & non-overflowing lengths** | Refinement types (`offset + len <= buf.len`, checked arithmetic) | Explicit runtime bounds checks + checked integer ops | **Compile-pass + compile-fail tests** + malformed binary fuzz corpus. |
| **No unvalidated record decoding** | Newtype/opaque `ValidatedRecord` constructed only after magic, bounds, UTF-8, and checksum pass | Same type-state wrapper with runtime validation | Codec unit tests attempting decode of corrupt frames. |
| **Valid `prev_offset` backward chain** | Refinement `prev_offset == 0 \|\| (64 <= prev_offset && prev_offset < current_offset)` + runtime ID/revision match on target | Full runtime validation + max chain-hop guard | Malformed binary fixture with forward/self/cross-ID `prev_offset`. |
| **Zero `unsafe` in BloodDB core** | Pure safe Blood (`0` explicit `unsafe` blocks in `src/`) | Document exact TCB boundary (Blood compiler, runtime, stdlib, OS syscalls) | Static source check + Stage B compiler audit. |

> **Golden rule:** Never delete a runtime validation check based on assumptions about Blood's optimizer or refinement prover unless a compile-fail test proves the compiler enforces that exact invariant statically.

---

## 3. Resource Exhaustion & Allocation Guards

To prevent OOM crashes or CPU hangs on hostile inputs:
- **Hard limits enforced before allocation:**
  - `MAX_ID_BYTES = 256`
  - `MAX_DOC_BYTES = 16 MiB`
  - `MAX_JSON_DEPTH = 64`
  - `MAX_FRAME_BYTES = 40 + MAX_ID_BYTES + MAX_DOC_BYTES`
- **File-size bound check:** Before allocating a buffer of size `total_frame_len` during decode, verify `record_offset + total_frame_len <= actual_file_size` AND `total_frame_len <= MAX_FRAME_BYTES`.
- **Chain loop protection:** When traversing `prev_offset` chains in `history` or `get --rev`, verify strict monotonic decrease of both `offset` and `revision` at every hop (`next_offset < cur_offset` and `next_rev < cur_rev`). Any violation immediately halts with `ERR_CORRUPT`.
- **Diagnostic hygiene:** Error logs include error code, byte offset, line number, or document ID (truncated if needed) — never raw document JSON content.
