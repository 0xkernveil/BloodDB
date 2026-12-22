# BloodDB Security Model & Verifiable Safety Boundaries

**v0.1 experimental** · macOS arm64 · 2026-12-23

---

## 1. Threat Model (P0)

### In-Scope Threats
BloodDB is designed to fail safely and predictably when confronted with:
1. **Untrusted or malformed JSON inputs:** invalid UTF-8, syntax errors, non-object top-level values, duplicate keys, deep nesting bombs (`depth > 64`), oversized payloads (`> 16 MiB`), oversized IDs and IDs containing NUL, CR or LF.
2. **Corrupted or untrusted `.bdb` files:** truncated headers, garbage `magic`, unknown format versions, corrupted length fields attempting out-of-bounds reads or giant heap allocations, cyclic or forward `prev_offset` pointers, silent bit-rot caught by checksums, torn tails from interrupted writes.
3. **Storage & I/O faults:** `EIO`, `ENOSPC`, short reads, short writes, unexpected EOF, permission errors.
4. **Local API/CLI misuse:** invalid revision numbers (`0`, negative, `> latest_rev`), deleting non-existent IDs, accidental secret leakage in error logs (never echo full document bodies into stderr diagnostics).

### Out-of-Scope Threats (Explicit Non-Guarantees)
BloodDB P0 is **not** a security boundary against:
- Local attackers or privileged processes with read/write access to the `.bdb` file on disk.
- Adversarial file modification / forgery: **CRC32C checksums detect accidental corruption, NOT malicious tampering** (an attacker with disk write access can rewrite payloads and recompute checksums).
- Confidentiality at rest: **no encryption** in P0.
- Physical data erasure / GDPR right-to-be-forgotten: **`delete` appends a tombstone and preserves all prior revisions in the log.** Do not store secrets expecting `delete` to scrub them from disk.
- Network exposure: BloodDB has no network server or remote protocol.

Do **not** market BloodDB as "tamper-proof", "encrypted", "GDPR-compliant erasure", "zero-CVE", or "formally verified end-to-end".

---

## 2. What is checked

[Stage B](../research/blood-capabilities.md) verified that the pinned compiler rejects an unprovided filesystem effect. The codec declares no effects. The application contains no explicit `unsafe` blocks. The trusted code includes the Blood compiler, runtime and standard library, Clang and the OS. The pre-alpha compiler provides no end-to-end correctness guarantee.

| Boundary | Enforcement |
|---|---|
| Input | Reject malformed UTF-8, lone surrogates, duplicate decoded object keys, invalid numerics and excessive nesting. Random keyed maps hold IDs and decoded object keys. |
| Frame | Check magic, header CRC32C, flags, lengths, total size and remaining file bytes before fetching the frame. Check full CRC32C and ID before replay. |
| Replay | Revalidate every payload. Require the exact next revision and the previous head of that ID. A tombstone must follow a live version. Backward traversal checks decreasing offsets and revisions. |
| Files | Create new files exclusively with mode `0600` subject to umask. Open existing databases without following the final symlink. Require regular files and cooperative locks. Recovery refuses to replace an existing name. |
| Diagnostics | Use fixed messages and optional import line/count fields. Do not send raw payloads to stderr. Prefer `--stdin` or `--file` to avoid exposing payloads in the command line. |

These are explicit runtime checks except where a compile-fail probe demonstrates a static constraint. Work in a trusted directory. Directory components, paths to user-supplied import files and outside processes are not sandboxed. The database is local plaintext. Neither an unkeyed checksum nor the UUID authenticates a file.

## 3. Resource limits

- ID length is 1–256 UTF-8 bytes. Document length is at most 16 MiB. Maximum nesting depth is 64 including the top-level object. Numeric tokens are at most 128 characters.
- A v0 frame includes a 40-byte header and a four-byte trailer. Its maximum size is `44 + 256 + 16 * 1024 * 1024` bytes.
- Import and batch use 64 KiB input chunks. Batch permits 64 KiB of envelope overhead in addition to the document limit. Large inputs can occupy multiple buffers during validation and output.
- There is no global limit on distinct IDs, total log size or the number of versions of one ID. RAM, CPU and disk can still be exhausted. Apply external resource limits when handling untrusted files.

## 4. Verification

`make test` covers malformed wire data including valid-checksum violations, JSON mutations, maximum document size, lock contention, simulated faults and process interruption. `make sanitize` repeats the CLI suite against diagnostic builds. The LLVM 22 AddressSanitizer runtime worked on this Mac. Apple's Clang 17 AddressSanitizer runtime stalled during startup before main. Blood's `--ubsan` covers C and Objective-C sources only. Neither run proves absence of bugs.
