# BloodDB durability and recovery

## v0.6.0 on native format 2

A commit is a sealed group of edits. `batch --atomic` and a merge publish at most one group. Ordinary `batch` acknowledges each successful edit independently. Import can commit multiple groups. Metadata uses the same slot publication sequence. The write lock covers the complete operation.

1. Prepare the logical command, row frames, derived pages and seal. Append them at the committed end.
2. In default durable mode request `Fs.sync(fd, .Stable)`, then publish the new root in the alternate file slot. Request Stable again before reporting success. Buffered mode skips both syncs. A successful buffered acknowledgement can be lost on a crash.
3. On an I/O failure the writer is unusable. A failed operation or a missing reply may still have reached disk. Reopen, inspect `status`, `log` and `history`, and use the recorded heads for guarded retries.

**A power cut after a `--durability buffered` write can make the entire database unreadable, including earlier durable commits.** A new root can reach disk before the data it references. Use a separate file or a consistent snapshot copy for buffered work. A named snapshot inside the same file shares its failure risk.

### Inspection and recovery

Ordinary open checks the referenced paths and bounded overlay. It requires the exact published end. When both slots are valid, their generations must be consecutive after the first publication. A failed second sync followed by a successful retry can leave a gap after restart. Recovery and repair can reconstruct the slots if the full chain through the newest valid root verifies.

Run `verify DB` for a full replay. For suspected damage, preserve the source and try `recover DB --output NEW_DB`. As described in the [format contract](format-v2.md#verification-transfer-and-recovery), a fully sealed but unacknowledged group may survive recovery. Recovery discards incomplete or corrupt bytes beyond the published end. A damaged published record or seal, or a published end beyond EOF, stops default recovery and repair.

If you accept losing published work, run `blooddb recover DB --output NEW_DB --fallback-slot` on a preserved format 2 file. It tries normal recovery first. On corruption it can retry through the older valid slot only. The older chain must verify. I/O errors and unsupported features stop recovery. A successful rollback reports `"fallback_slot":true`, `dropped_gen` (the newest discarded generation), `recovered_gen` and `recovered_rev`. A generation gap can cost several commits. Inspect `verify NEW_DB`, `log NEW_DB` and application data before using the result. The source stays untouched. In-place repair has no fallback option.

`repair DB [--backup PATH]` reconstructs a temporary sibling. On a change it creates an exclusive, synchronized backup first (default `DB.bak`), rechecks the source identity and size, then renames and syncs the directory. This path forces durable publication. Readers and writers check pathname identity after locking when the filesystem provides file IDs. A replaced or missing path fails with `ERR_IO`. Repair affects that pathname only. Existing backups and outputs are never overwritten. The caller must coordinate with other users of that directory. A late I/O error can leave complete output or a backup. Inspect both before retrying.

### Fault evidence and limits

[The F13 test](../src/publication_tests.blood) starts with one acknowledged value and a pinned snapshot, then attempts a 601-edit group spanning CoW pages. Seven service call boundaries × 16 simulated restarts plus a success case exercise both barriers and root publication. It checks the entire old or new view and the old snapshot. [Native process tests](../tests/test_v2.py) include truncation around the seal, a published end beyond EOF, damaged slots, swapped pages, backup refusal and F14 termination during buffered import. [Compatibility tests](../tests/test_layout.py) exercise repair and page replay on the earlier layout.

Darwin Stable may fall back to `fsync` as described below. Simulation and SIGKILL do not reproduce physical power loss or every device failure. The [browser volume](embedding.md#webassembly) has no durable mode.

---

## Historical format 1 policy and original fault matrix

The sections below describe the v0.1 log. F13 is covered on format 2 above. The v0.6.0 CLI also supports backed-up repair of a recognized format 1 torn suffix.

**v0.1 experimental** · macOS arm64 · Blood 0.0.19

## Commit unit

A put, deletion or restore appends one complete frame. Acknowledgement follows the requested write policy and index update. There is no multi-record transaction. `import` stops on an invalid line and reports its physical line number and the number already accepted. `batch` reports individual validation errors inline and can continue. A fatal storage error ends the stream.

| Global option before the command | Acknowledgement boundary |
|---|---|
| `--durability durable` (default) | Full frame written, then a successful `std.sys.Fs.sync(fd, .Stable)` for that frame. Creation and recovery additionally sync the parent directory. |
| `--durability buffered` | Full frame accepted by the OS. There is no explicit file or directory sync. A crash can lose acknowledged buffered operations. |

The mode applies to one invocation. It is not stored in the database. Using `batch` amortizes opening the file but still issues one sync per successful durable mutation.

[Blood's Darwin implementation](https://github.com/anomalyco/blood/blob/v0.0.19/std/sys/fs/os.blood#L773-L810) tries `F_FULLFSYNC` for Stable and falls back to `fsync` on `EINVAL` or `ENOTSUP`. The service does not tell the caller which path succeeded. The [capability probes](../research/blood-capabilities.md) verified successful service calls and propagation of injected failures. There is no physical power-loss test. Storage hardware can also damage earlier sectors. For the SQLite WAL comparison, `synchronous=FULL` and `fullfsync=ON` are separate settings.

## Failure and reopening

An append marks the handle degraded before writing. A failed write or sync leaves the in-memory head and revision unchanged. Subsequent use requires reopening. A write that returned `ERR_IO` can still be present, absent or incomplete on disk. A process can also lose its output pipe after a successful commit. Inspect history before retrying an ambiguous operation.

Ordinary open checks the [v0 format](file-format.md), full JSON payloads, consecutive global revisions and the exact per-ID history chain. It never truncates the file. A partial trailing header must match the available magic prefix or be all zero and shorter than 40 bytes. A checked header with an incomplete body or trailer also qualifies as `ERR_TORN_TAIL`. A complete invalid header, a failed frame checksum, a revision gap or an invalid chain is `ERR_CORRUPT`, even on the last record. A shorter file ending exactly between valid frames is indistinguishable from an earlier valid database.

## Recovery

```sh
./build/blooddb recover source.bdb --output fresh.bdb
```

The source is opened read-only under a shared lock. Recovery accepts a clean log or an incomplete final frame. It copies bytes through the last verified frame into an exclusively created temporary sibling. It preserves the UUID and revisions. The destination appears via a same-directory hard link, which fails if the name already exists. The temporary name is then removed. Use a trusted local directory with hard-link support.

The default mode syncs the complete copy before linking and the directory after removing the temporary name. A late directory sync or close error can leave a complete destination even when the command fails. A crash can leave a temporary sibling. Check the source and destination before retrying. There is no in-place repair. The response includes `source`, `output`, `recovered_rev`, `valid_bytes` and `dropped_trailing_bytes`.

## Local concurrency

Regular database files use nonblocking advisory locks. Reads and recovery take shared locks. Creation, mutations, import and the entire batch session take exclusive locks. A conflict returns `ERR_IO`. `--lock-timeout-ms N` may retry that contention for up to `N` milliseconds; the default `0` still fails immediately. Cooperative access on the tested local filesystem is the supported case. Never edit, rename or copy a file while another process may be writing it. A failed init can leave an incomplete file that a later init refuses to overwrite.

## Evidence

Run `make test`. The [native fault suite](../src/fault_tests.blood) wraps production filesystem calls in `FaultFs` over Blood's `SimFs` and `SimDisk`. It tests 26 cut points for init, put, put, delete and restore, and 15 for prefix recovery, each with 16 reboot seeds. The close fault is injected after the underlying close. These counts refer to service boundaries, not all kernel instructions. A separate failed-sync test uses 32 reboot seeds. The simulated disk distinguishes volatile and persisted data and directory entries.

The [CLI tests](../tests/test_cli.py) cross-check the acknowledged prefix against the [behavioral oracle](../reference/model.py) and [independent encoder](../tests/wire.py). They also try every interior cut of a final frame, flip one bit at each byte of a three-record file, construct invalid histories with valid checksums, and terminate a real child during buffered import. F13 requires a transaction format beyond v0.1.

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
