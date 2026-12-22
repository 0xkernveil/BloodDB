# BloodDB v0.1 architecture

The [Path C decision](decisions/ADR-006-embedded-versioned-evolution-path-c.md) separates an append-only value log, a derived index and document semantics. The first implementation is a local CLI on macOS arm64. It accepts JSON objects only.

## Boundaries

| Module | Responsibility |
|---|---|
| [codec](../src/codec.blood) | Pure v0 framing, little-endian fields, ID checks, header CRC32C and frame CRC32C. |
| [document](../src/document.blood) | Pure JSON parsing, decoded key uniqueness, depth and number limits. Receives a random map key from the caller. |
| [storage](../src/storage.blood) | Exact offset I/O, bounded read windows, replay, append and sync. Receives a mandatory value validator from the API when scanning. |
| [files](../src/files.blood) | Exclusive creation, locks and publication of recovery output. |
| [index](../src/index.blood) | Rebuildable keyed map of ID to latest revision, offset and tombstone flag. Also tracks the global revision and verified end. |
| [api](../src/api.blood) | JSON validation policy, latest and historical lookup, delete, history and restore. |
| [main](../src/main.blood), [streams](../src/streams.blood), [output](../src/output.blood) | CLI arguments, input framing, JSONL envelopes, diagnostics and output. |

The file boundary uses Blood's `std.sys.Fs` service. [Fault tests](../src/fault_tests.blood) replace the service while calling the production functions. The CLI declares no network or clock capability. The separate benchmark entry point adds a clock.

## Opening the file

The CLI opens a regular file, takes a nonblocking advisory lock and reads the file size under that lock. The 64-byte header is checked first. Sequential reads prefetch up to 256 KiB for ordinary records. If a checked frame is larger than the window, the reader loads that frame in full. An untrusted length cannot cause an arbitrary seek or allocation before the header checksum and size checks.

Every record must have the next global revision and point to the exact previous head of its ID. Replay verifies the full-frame checksum, ID and every historical payload, even if a later record hides it. A first or repeated tombstone is invalid. The index contains no document bodies. A new random SipHash key is used on every open.

Opening costs O(S) for S bytes of history. A new CLI process pays this cost for each operation. `batch` holds the lock and index across requests. See [measurements](../benchmarks/results/native_summary.md) for the individual costs. A persisted index and an explicit choice between fast open and full verification are planned for v0.2.

## Writes and reads

1. Validate the ID and input. For restore, resolve a live version at the requested global revision.
2. Frame the bytes with the next revision and the head offset for that key. An empty payload denotes deletion. A restore appends the original bytes as a new put.
3. Write at the verified logical end, retry short writes and apply the configured sync policy. The handle is marked degraded until this sequence and the index update succeed.
4. Only then acknowledge the operation. Failed writes and syncs end the command. An unacknowledged frame may be visible on a subsequent open.

Latest lookup starts with an expected O(1) map operation, then reads and verifies the frame. Historical lookup walks backward at most k records for an ID with k revisions. Both revisions and offsets must decrease and all IDs must match. History first collects those k offsets, then streams rows in ascending order. Live export sorts the unique IDs by UTF-8 bytes. Full export walks the log in revision order.

## Memory and growth

RAM scales with the number and length of distinct IDs, including deleted IDs. A document can also require the input buffer, frame buffer, decoded key sets and output buffer. Full history for a single key needs O(k) temporary offsets. Live export needs a sorted key list. Input limits bound individual records, while the database and total RAM usage can keep growing. There is no compaction in v0.1.

See the [format](file-format.md), [operation contract](semantics.md) and [failure policy](durability.md).
