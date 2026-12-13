# BloodDB Durability, Crash Consistency & Deterministic Fault Testing

**Status:** Stage A Specification (Hardened Post-Audit; OS sync & `FaultFs` gated on Stage B `C05`, `C07`, `C08`, `C18`)  
**Date:** 2026-12-13  

---

## 1. Fundamental Distinction: Append-Only != Transactional

Append-only framing gives clean sequential recovery and immutable history, **not** multi-record ACID transactions:

- **P0 Commit Unit:** Exactly **one complete, checksummed record** (`put`, `delete`, or `restore`).
- **P0 Batch Import (`import`) / `batch`:** Writes records sequentially. If interrupted or if line `K` fails validation, records `0..K-1` may already be committed. BloodDB reports the exact valid prefix count and never claims all-or-nothing batch atomicity in P0.
- **P1 Atomic Batches:** Require an explicit multi-record transaction envelope / commit marker and dedicated crash-recovery tests before being offered.

---

## 2. Explicit Write Modes

BloodDB separates durability semantics cleanly so users and benchmarks never confuse buffered OS writes with disk-synced commits:

| Mode | Confirmation Boundary | Crash Survival Semantics | Availability |
|---|---|---|---|
| `buffered` | Confirmed once bytes are written to the OS file layer (page cache). | Survives clean process exit; **may lose recently confirmed records** on sudden power loss or kernel panic. | Always available if Blood supports basic File I/O (`C03`). |
| `durable` | Confirmed **only after** OS-level storage sync completes without error. | Aimed at preserving confirmed single-record commits across power loss within the guarantees of the underlying OS/FS/hardware. | **Gated on Stage B (`C05`).** If Blood lacks verified sync APIs, `--durability durable` MUST be disabled/unavailable — never faked. |

### OS-Specific Sync Nuances (Corrected Post-Audit)
- **macOS (APFS / arm64):**
  - Standard POSIX `fsync()` on macOS flushes OS kernel buffers to the drive, **not** necessarily through the drive's volatile write cache. Physical platter/NVMe cache barrier requires `fcntl(fd, F_FULLFSYNC)`.
  - **SQLite clarification (verified on SQLite 3.53.1):** Setting `PRAGMA synchronous = FULL` in WAL mode syncs the WAL on every commit, but **`PRAGMA fullfsync` is a separate setting that defaults to `0` (OFF)!** Comparing against true `F_FULLFSYNC` requires explicitly setting `PRAGMA synchronous = FULL; PRAGMA fullfsync = ON;` and reading back both PRAGMA values.
  - Stage B (`C05`) MUST inspect whether Blood's stdlib calls `fsync()` or `fcntl(F_FULLFSYNC)` on macOS and match benchmark categories accurately.
- **Linux (ext4 / xfs / btrfs):** `fsync(fd)` on the data file plus `fsync(parent_dir_fd)` after initial file creation (`init`), `recover --output`, or atomic rename.
- **Process kill vs. power loss:** Killing a process (`SIGKILL`) tests torn-write framing and replay, **not** disk write-cache durability under sudden power loss.
- **Physical boundary caveat:** Append-only API semantics alone cannot prove that a failing storage device won't corrupt previously written sectors; checksums detect such corruption (`ERR_CORRUPT`) rather than preventing hardware faults.

---

## 3. Recovery & Corruption Policy (P0 Must Never Brick a Database!)

1. **Normal Open:** Validate 64-byte file header, scan records sequentially from offset `64`, verifying `header_crc32c`, lengths, `frame_crc32c`, monotonic revisions, and `prev_offset` chains.
2. **Conservative `TORN_TAIL` vs. `ERR_CORRUPT`:**
   - Only a **structurally incomplete trailing frame** (partial header `< 40 B` or valid header whose body extends past EOF) is classified as `TORN_TAIL`.
   - A **complete frame with a bad `frame_crc32c`** (even if it is the last frame in the file!) is **always `ERR_CORRUPT`** — never downgraded to `TORN_TAIL`, because BloodDB cannot prove that revision wasn't previously acknowledged.
   - **Never auto-truncates or silently modifies a damaged file on open.**
   - **Mutating operations refuse to append** to a database with an unrepaired `TORN_TAIL`.
3. **Mandatory P0 Safe Recovery (`blooddb recover <source.bdb> --output <recovered.bdb>`):**
   - Because P0 refuses writes onto a `TORN_TAIL` file, deferring all recovery to P1 would permanently brick a user's P0 database after a single crashed import!
   - Therefore P0 includes **`blooddb recover <source.bdb> --output <recovered.bdb>`**:
     * Refuses if `<recovered.bdb>` already exists (`ERR_ALREADY_EXISTS`).
     * Copies the verified valid prefix (`0 .. valid_end_offset`) into `<recovered.bdb>`, preserving `<source.bdb>` untouched, syncs `<recovered.bdb>` (when `durable` is available), and reports exact JSON `{ "source", "output", "recovered_rev", "valid_bytes", "dropped_trailing_bytes" }`.
     * Refuses to recover `ERR_CORRUPT` mid-file or corrupt-CRC frames unless an explicit forensic flag is later designed — never silently discards corrupted data!
   - Full in-place `repair` (atomic backup + swap) remains P1.
4. **Write / Sync Failure Handling:**
   - If a write or sync syscall returns an error, BloodDB **does not** advance in-memory `index` or `last_rev`, marks the handle degraded/closed, and returns `ERR_IO`.
   - Honest caveat: an unconfirmed write that returned `ERR_IO` after partial/full kernel submission *might* still appear on disk after restart (or leave a torn tail); BloodDB does not promise an unconfirmed operation is guaranteed absent without reopening the log.

---

## 4. Systematic Persistence-Boundary Fault Injection (`FaultFs` DST)

BloodDB isolates all filesystem operations behind a single `Fs` boundary (`ADR-004`). Whether backed by Blood's native typed-effect handler substitution (`C08`) or a clean interface fallback, `FaultFs` MUST explicitly model:
1. **Unflushed page-cache state** (bytes accepted by `write` since last `sync`),
2. **Durable disk state** (bytes persisted via `sync`),
3. **Directory metadata state** (file creation / rename durability via parent dir sync),
4. **Open file descriptors & positions**, and
5. **Simulated abrupt power-loss / reboot** (discarding or partially/reordered flushing unflushed buffers while preserving everything before the last completed `sync`).

### Required Fault Injection Matrix (F1 – F14)

| # | Scenario | Simulated Injection | Required Outcome |
|---|---|---|---|
| F1 | **Torn header** | Crash after writing `1..39` bytes of record header | `TORN_TAIL`; prior durable revs intact; `recover --output` succeeds. |
| F2 | **Torn body / trailer** | Crash mid-ID, mid-JSON payload, or mid-`frame_crc32c` | `TORN_TAIL`; zero partial record visible; `recover --output` succeeds. |
| F3 | **Sync failure (`EIO` on `fsync`)** | `write` succeeds, `sync` returns `EIO` | Caller gets `ERR_IO`; in-memory index unchanged; handle degraded; reopen deterministic. |
| F4 | **Short successful `write`** | OS `write` returns `k < n` bytes without error | Write loop MUST retry remaining bytes until `n` written or real error — never silently leave a short frame! |
| F5 | **Short successful `read`** | OS `read` returns `k < n` bytes before EOF | Read loop MUST retry until exact `n` bytes or true EOF. |
| F6 | **Partial write followed by `ENOSPC`/`EIO`** | First chunk lands, retry fails with `ENOSPC` | Caller gets `ERR_IO`; handle degraded; reopen reports `TORN_TAIL`, prior durable revs intact. |
| F7 | **Failure during `init`** | Crash/error while writing 64B header or syncing parent dir | Reopen cleanly rejects incomplete/missing header with `ERR_CORRUPT`/`ERR_IO`. |
| F8 | **Corrupt CRC on last COMPLETE record** | Flip 1 bit in final synced record | Hard **`ERR_CORRUPT`** (exit code `4`) — NEVER downgraded to `TORN_TAIL`! |
| F9 | **Corrupt mid-file record** | Flip 1 bit in header, ID, payload, `prev_offset`, or CRC of record `k < N` | Hard **`ERR_CORRUPT`** (exit code `4`); never silently truncates `k+1..N`. |
| F10 | **Reordered unsynced writes** | Drop or reorder dirty writes after last `sync` on simulated power loss | Every rev confirmed **before** last `sync` survives 100%; post-sync gap/garbage caught by `header_crc32c`/rev/CRC checks. |
| F11 | **Failure during `recover --output`** | `EIO`/`ENOSPC` mid-recovery copy | Source `.bdb` remains 100% unmodified; incomplete output never treated as clean DB. |
| F12 | **Recovery after prior sync failure** | Reopen DB after F3, verify valid prefix, run `recover --output` if torn | Exact deterministic state matching valid durable prefix. |
| F13 | **Incomplete P1 atomic batch** | Crash before P1 commit marker | Entire uncommitted batch ignored on replay. |
| F14 | **Real process kill (`SIGKILL`)** | Kill real `blooddb` child process mid-import in temp dir | Complements `FaultFs` DST (explicitly documented as *not* identical to hardware power loss). |

### Exhaustive Boundary Sweep (Stage C)
For a canonical workload (`init → put → put → delete → restore`), sweep `fail_at_op = 1..K` across every `Fs` syscall in `FaultFs`, reboot a fresh `BloodDB` instance on the resulting state, and assert every durable revision acknowledged before `fail_at_op` matches `reference/model.py` byte-for-byte.

---

## 5. Concurrency Boundary (P0)

- P0 is strictly **single local file, single writer process**.
- `C18` (cross-process file locking `flock`/`fcntl`) is promoted to **P0 audit** in Stage B:
  - If available: acquire shared lock on reads and exclusive lock on writes.
  - If unavailable: document single-process usage prominently and do **not** claim safe concurrent multi-process access.
