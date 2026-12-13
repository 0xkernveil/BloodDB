# BloodDB Durability, Crash Consistency & Deterministic Fault Testing

**Status:** Stage A Specification (OS sync primitives & typed-effect DST contingent on Stage B `C05`, `C07`, `C08`)  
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
| `buffered` | Confirmed once bytes are written to the OS file layer (page cache). | Survives clean process exit; **may lose recently confirmed records** on sudden power loss or kernel panic. | Always available if Blood supports basic File I/O (`C03`). |
| `durable` | Confirmed **only after** OS-level storage sync completes without error. | Aimed at preserving confirmed single-record commits across power loss within the guarantees of the underlying OS/FS/hardware. | **Gated on Stage B (`C05`).** If Blood lacks verified sync APIs, `--durability durable` MUST be disabled/unavailable — never faked. |

### OS-Specific Sync Nuances (To Verify in Stage B)
- **macOS (APFS / arm64):** Standard POSIX `fsync()` on macOS does **not** necessarily flush disk controller write caches; SQLite's `PRAGMA synchronous=FULL` uses `fcntl(fd, F_FULLFSYNC)`. Stage B MUST check which exact syscall Blood's stdlib calls on macOS and document it honestly — never claim `F_FULLFSYNC` equivalence if Blood only invokes `fsync()`.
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
4. **Explicit Repair:**
   - `blooddb repair <db_path>` copies `<db_path>` to `<db_path>.bak.<timestamp>` (refusing to proceed if backup fails), then truncates strictly to `valid_end_offset` (or copies valid prefix to a temp file, syncs it, and atomically renames).
   - Never silently drops data; prints exact byte range removed and last preserved revision.
5. **Write / Sync Failure Handling:**
   - If a write or sync syscall returns an error mid-operation, BloodDB **does not** advance in-memory `index` or `last_rev`, refuses further writes on that handle, and returns `ERR_IO`.
   - Honest caveat: an unconfirmed write that returned `ERR_IO` after partial/full kernel submission *might* still appear on disk after restart (or leave a torn tail); BloodDB does not promise that an unconfirmed operation is guaranteed absent without checking the reopened log.

---

## 4. Systematic Persistence-Boundary Fault Injection (Typed-Effect DST)

If Stage B (`C08`) confirms Blood's typed effects support replaceable in-memory `Fs` handlers (`FaultFs`), BloodDB will implement **deterministic boundary-by-boundary crash testing** (similar in spirit to FoundationDB / TigerBeetle simulation testing, but with zero `LD_PRELOAD` hacks and zero temp directories).

### Required Fault Scenarios

| # | Scenario | Simulated Failure Injection | Required BloodDB Outcome |
|---|---|---|---|
| F1 | **Interrupted write (torn header)** | Truncate write at byte `1..35` of a record header | Reopen detects `TORN_TAIL` at previous valid offset; all prior durable revisions preserved; new writes blocked until `repair`. |
| F2 | **Partial write (torn body / checksum)** | Truncate write mid-ID, mid-JSON payload, or mid-checksum trailer | Reopen detects `TORN_TAIL`; zero partial record visible in `get`/`history`/`export`. |
| F3 | **Disk synchronization failure (`EIO` on `fsync`)** | `write` succeeds, `sync` returns `EIO` | Caller receives `ERR_IO`; in-memory index does NOT advance; handle marked degraded; reopen verifies exact on-disk prefix cleanly. |
| F4 | **Insufficient disk space (`ENOSPC`)** | Short write + `ENOSPC` mid-record | Caller receives `ERR_IO`; previously confirmed revisions remain readable after reopen/repair. |
| F5 | **Corrupted record (mid-file bit-flip)** | Flip 1 bit in header, ID, payload, `prev_offset`, or checksum of record `k < N` | Hard `ERR_CORRUPT` (exit code `4`); never silently truncates valid trailing records `k+1..N`. |
| F6 | **Reordered unsynced persistence** | In `FaultFs` power-loss model, drop or reorder dirty buffers written since last `sync` (e.g., record `N+1` lands while record `N` is zeros) | All revisions acknowledged **before** the last completed `sync` survive 100%; any gap/garbage after last `sync` is caught by magic/revision/checksum checks — never silently accepted! |
| F7 | **Incomplete P1 atomic batch (when P1 implemented)** | Crash after writing batch records but before commit marker | Entire uncommitted batch ignored on replay; prior committed prefix intact. |
| F8 | **Real process termination (`SIGKILL`)** | Kill real `blooddb` child process mid-import in isolated temp dir | Complements `FaultFs` simulation; verifies real OS write framing (explicitly documented as *not* identical to hardware power loss). |

### Exhaustive Boundary Sweep Goal (Stage C)
For a multi-step workload (`init → put → put → delete → restore`), sweep `fail_at_op = 1, 2, ..., K` across every single `Fs` call in `FaultFs`, rebooting a fresh `BloodDB` instance on the resulting byte buffer after each fault and asserting:
1. Every revision acknowledged as `durable` before `fail_at_op` is **present and byte-identical** to `reference/model.py`.
2. Zero unvalidated or partially written records are ever returned as live data.

---

## 5. Concurrency Boundary (P0)

- P0 is strictly **single local file, single writer process**.
- Stage B (`C18`) checks whether Blood provides cross-platform advisory/exclusive file locks (`flock` / `fcntl`).
  - If available: acquire shared lock on reads and exclusive lock on writes.
  - If unavailable: document single-process usage explicitly and **do not** claim safe concurrent multi-process access.
