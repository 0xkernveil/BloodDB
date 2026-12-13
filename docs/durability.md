# BloodDB Durability & Recovery Model

**Status:** Stage A Specification (OS sync primitives contingent on Stage B Blood verification)  
**Date:** 2026-12-13  

---

## 1. Fundamental Distinction: Append-Only != Transactional

Append-only framing gives clean sequential recovery and immutable history, **not** multi-record ACID transactions:

- **P0 Commit Unit:** Exactly **one complete, checksummed record** (`put`, `delete`, or `restore`).
- **P0 Batch Import (`import`):** Writes records sequentially. If interrupted or if line `K` fails validation, records `0..K-1` may already be committed. BloodDB reports the exact valid prefix count and never claims all-or-nothing batch atomicity in P0.
- **P1 Atomic Batches:** Require an explicit multi-record transaction envelope / commit marker and dedicated crash-recovery tests before being offered.

---

## 2. Explicit Write Modes

BloodDB separates durability semantics cleanly so users and benchmarks never confuse buffered OS writes with disk-synced commits:

| Mode | Confirmation Boundary | Crash Survival Semantics | Availability |
|---|---|---|---|
| `buffered` | Confirmed once bytes are written to the OS file layer (page cache). | Survives clean process exit; **may lose recently confirmed records** on sudden power loss or kernel panic. | Always available if Blood supports basic File I/O (`C3`). |
| `durable` | Confirmed **only after** OS-level storage sync completes without error. | Aimed at preserving confirmed single-record commits across power loss within the guarantees of the underlying OS/FS/hardware. | **Gated on Stage B (`C4`).** If Blood lacks verified sync APIs, `--durability durable` MUST be disabled/unavailable — never faked. |

### OS-Specific Sync Nuances (To Verify in Stage B)
- **macOS (APFS / arm64):** Standard POSIX `fsync()` on macOS does **not** necessarily flush disk controller write caches; SQLite's `PRAGMA synchronous=FULL` uses `fcntl(fd, F_FULLFSYNC)` (or `F_BARRIERFSYNC`). Stage B MUST check which exact syscall Blood's stdlib calls on macOS and document it honestly — never claim `F_FULLFSYNC` equivalence if Blood only invokes `fsync()`.
- **Linux (ext4 / xfs / btrfs):** `fsync(fd)` on the data file plus `fsync(parent_dir_fd)` after initial file creation (`init`) or atomic rename (`repair` / checkpoint).
- **Process kill vs. power loss:** Killing a process (`SIGKILL`) tests torn-write framing and replay, **not** disk write-cache durability under sudden power loss. Test reports must never equate the two.

---

## 3. Recovery & Corruption Policy

1. **Normal Open:** Scan from offset `64` to EOF, verifying headers, bounds, monotonic revisions, `prev_offset` chains, and checksums.
2. **Torn Tail Detection (`TORN_TAIL`):**
   - Occurs if a crash or short write leaves partial bytes at the very end of the `.bdb` file.
   - BloodDB stops at `valid_end_offset`, reports exact `valid_rev`, `valid_end_offset`, and `trailing_corrupt_bytes` on stderr.
   - **Never auto-truncates or silently modifies the file on open.**
   - **Mutating operations refuse to append** to a database with an unrepaired torn tail (otherwise new records would follow garbage bytes, creating permanent mid-file corruption).
3. **Mid-File Corruption (`CORRUPT_MIDFILE`):**
   - Any header corruption, checksum failure followed by valid frames, broken revision monotonicity, or broken `prev_offset` pointer is a **hard error** (`ERR_CORRUPT`, exit code `4`).
   - BloodDB refuses to guess or silently discard data after a corrupted middle record.
4. **Explicit Repair (P1 — or minimal explicit CLI tool in P0 if needed):**
   - `blooddb repair <db_path>` copies `<db_path>` to `<db_path>.bak.<timestamp>` (or refuses unless backup succeeds), then truncates strictly to `valid_end_offset` (or copies valid prefix to a temp file, syncs it, and atomically renames).
   - Never silently drops data; prints exact byte range removed and last preserved revision.
5. **Write / Sync Failure Handling:**
   - If a write or sync syscall returns an error mid-operation, BloodDB **does not** advance in-memory `index` or `last_rev`, refuses further writes on that handle, and returns `ERR_IO`.
   - Honest caveat: an unconfirmed write that returned `ERR_IO` after partial/full kernel submission *might* still appear on disk after restart (or leave a torn tail); BloodDB does not promise that an unconfirmed operation is guaranteed absent without checking the reopened log.

---

## 4. Concurrency Boundary (P0)

- P0 is strictly **single local file, single writer process**.
- Stage B (`C5`) checks whether Blood provides cross-platform advisory/exclusive file locks (`flock` / `fcntl`).
  - If available: acquire shared lock on reads (or snapshot scan) and exclusive lock on writes.
  - If unavailable: document single-process usage explicitly and **do not** claim safe concurrent multi-process access.
