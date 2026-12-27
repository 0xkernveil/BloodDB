# BloodDB Security Model & Verifiable Safety Boundaries

## Agent and SDK access in v0.8.0-dev

- Before modifying an existing database, the engine checks the locked descriptor's Blood 0.0.23 `Stat.nlink`. Any count other than one returns `ERR_IO`, including for repair. Zero means unavailable or unlinked. Read-only engine calls still work through hard links. This check cannot prevent later link changes in an untrusted directory.
- The [stdio server](../mcp/README.md) runs with the caller's OS permissions. Pin a single disposable file with `--db` in a private directory. Use `--root` only when the agent may read and modify every permitted database there. Filename and link checks rely on the directory remaining trusted throughout each call.
- Tool calls can return data to the host application, logs or a remote model. Treat returned text as data. Require approval for writes, review both branch heads and keep independent backups. Anyone allowed to invoke these tools can request mutations. A branch or a merge guard does not identify a user.
- Search predicates and graph traversal bounds scope one result. They grant no access control. A caller can omit a filter or read an individual key. Documents, edge properties, query text and field names may contain sensitive or misleading content.
- A native session refreshes after a change to the locked file, metadata or publication. This relies on cooperating writers and reliable filesystem metadata. Use `verify` for whole-file integrity checks. After an ambiguous failure, inspect the committed state before issuing another mutation.
- The [Node SDK](../bindings/node/README.md) trusts its executable and low-level arguments. Use high-level operations for ordinary input. The CLI backend exposes command arguments including edge properties to local process inspection. A timeout or interrupted response can follow a committed write. Check the database before deciding whether another write is appropriate.

## v0.4.1 additions for format 2

Use a trusted local directory, coordinate writers and back up data separately. CRC32C and linked page tags detect accidental damage. They do not authenticate files. Treat database files, archives, saved browser images, and backups as sensitive plaintext. A dropped branch, deletion or compaction output does not erase source data.

- Fast open checks the paths it reads. Run `verify` to replay all groups. Neither path establishes the origin or trustworthiness of a file. See [recovery](durability.md).
- Typed values have a 16 MiB payload limit. An atomic group admits at most 32 MiB of row frames and 65,536 edits. Merge candidates, snapshots, staged pages, JSON validation structures and captured output may require additional memory. Apply external resource limits for large files.
- Arguments to the native [C and Python adapters](embedding.md) can select filesystem paths. Pass trusted commands and buffers, check the packed status and avoid blind write retries. Exposure through a service would need its own access policy and path controls.
- The [offline example](../examples/playground/index.html) loads one local copy, inserts data as text and blocks network connections with a content security policy. The 64 MiB image limit is independent of working memory. An embedding host supplies the actual storage and randomness.
- In [memory-enabled files](memory.md), embedding data and graph links are ordinary versioned rows with reserved key rules. Treat them as sensitive data too. An application controls model provenance and consistency with source documents.

## Original format 1 review

The following describes the original full-scan log and its resource limits. The additional behaviors above apply to new files.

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
