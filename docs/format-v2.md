# BloodDB format 2

This is the experimental successor to [format 1](file-format.md). The default `init` creates format 2. Use `init DB --format v0` only for compatibility. Both readers remain available. No existing file is upgraded on open. The old reader rejects format 2. All integers below are unsigned and little-endian. Lengths count bytes. CRC means the same CRC32C as in format 1.

## Layout and publication

| File offset | Object |
| --- | --- |
| 0 | 64-byte BLDB header, version 2, required feature mask at byte 12, UUID, retention floor, CRC. |
| 4096, 8192 | Alternating 64-byte SUP2 slots in separate zero-padded 4 KiB regions |
| 12288 onward | Append-only groups of TXN2, names, immutable REC1 frames, zero or more 4096-byte PAG2 pages and a 384-byte END2 seal |

All files require bits 1, 2 and 4 for typed rows, pages and the commit graph. Additional required bits describe retention (8), agent memory (16) and packed pages (32). Unknown bits and inconsistent retention floors fail closed.

| Layout | Plain | With retention | Memory | Memory with retention |
| --- | ---: | ---: | ---: | ---: |
| Original format 2 | 7 | 15 | 23 | 31 |
| Packed, default for new files | 39 | 47 | 55 | 63 |

`status DB` exposes `required_features`. Appending, recovery, repair and a dump/load round trip preserve the layout of an existing format 2 file. `compact DB --output NEW_DB` selects the packed layout in a separate file. An older reader that lacks bit 32 support rejects that result. [The compatibility test](../tests/test_layout.py) uses a reference digest from v0.4.0 for a deterministic 3,400-revision history.

The v0.9.0 session indexes, retrieval gates and Parquet export require no additional bits. The compatibility script also accepts a trusted v0.8.0 CLI. To check a locally built CLI against a trusted v0.7.0 executable from `809feab`, run `python3 tests/compat_v070.py --previous build/v070/blooddb` after `make build`. The [test](../tests/compat_v070.py) compares byte-level command output, exercises new read-only commands on an old file and exchanges writes in both directions for each packed layout above. It uses synthetic data and buffered writes.

Each SUP2 stores the header CRC, generation, end offset, seal CRC, 32 reserved zero bytes and its CRC. Both generation-zero slots refer to the end of the initial region and use the header CRC as their seal CRC. Generation `g` is published at `4096 * (1 + g % 2)`. Offsets are physical within this file, never sidecar offsets. Standard pointers carry an eight-byte offset and a four-byte target CRC. Zero means absent. The catalog reserves address 1 for an empty read view.

The write lock covers validation, staging, the entire append, a Stable barrier, the alternate slot write and the second Stable barrier. Only then is success reported. The previous slot remains available. Buffered mode skips both syncs. An I/O error poisons the writer. Retry from a newly opened handle after checking what reached disk. A missing acknowledgment alone cannot tell a caller whether a write landed. The model assumes a cooperative local filesystem and functioning synchronization. Device power loss and malicious changes are outside the guarantee. CRC detects accidental damage and does not establish authenticity.

## Logical commands

The 64-byte TXN2 prefix contains magic, opcode, three zeros, generation, previous global revision, row count and total row bytes (four u64), argument and source lengths (two u16), CRCs of row bytes, name and source (three u32), four zeros and the prefix CRC. The two UTF-8 argument strings and then exactly the declared rows follow it. The [codec](../src/format2.blood) defines the field offsets and [operation constants](../src/format2.blood). Transactions are limited to 65,536 frames and 32 MiB of encoded row data. A single value is limited to 16 MiB. A normal import flushes after 16,384 rows or 8 MiB. When a line fails input validation the valid prefix is committed.

REC1 reuses the 40-byte [v0 record header](file-format.md) and trailing CRC. Flag byte 5 must equal 1. Kinds 1, 2, 3 and 4 encode a validated JSON object, tombstone, UTF-8 text and bytes. Empty text and bytes are valid. Previous offsets follow the same key on the selected first-parent path, including earlier changes in the same atomic batch. Every value or tombstone consumes one global revision. Metadata consumes none. A commit ID is its unique generation within the file. Metadata generations can produce gaps in the sequence of commit IDs.

The header's u64 at offset 33 is zero for full history. A nonzero value requires feature bit 8 and gives the earliest supported revision. Bytes 41–59 are reserved zero. Opcode 9 (RETAIN) accepts strictly increasing sparse original revisions in a retained file. A zero-row RETAIN with the decimal global high-water mark as argument preserves a gap at the end. See [retention and commit identity](branches.md#compaction-and-retention).

Feature bit 16 reserves two key prefixes. [Vectors](memory.md) are kind 4 with exactly one to 16,384 little-endian f32 components. At least one component must be nonzero and all must be finite. Directed edges are kind 1 with a canonical escaped key and JSON properties. Either may have a tombstone. A file without this bit keeps all its original key semantics.

## Persistent trees and open cost

Each PAG2 page contains magic, its own offset, level, a reserved zero, a u16 count, a directory of `count + 1` u16 offsets, sorted entries, zero padding and a CRC. Entries are a link followed by a nonempty UTF-8 key. Internal keys are inclusive child maxima. Leaves point to rows or catalog entries. Decoding validates the directory before indexing, enforces descending child offsets, limits height to 16, and checks both CRC and parent tag. The encoder uses Blood's refined `PageOffset` type. A grouped update copies touched paths, sharing untouched children. Each entry consumes 14 bytes plus its key length from a 4,074-byte budget. Original pages fill greedily. With bit 32, when a split is needed and the remaining entries occupy less than 1.5 pages, the encoder moves trailing entries to the next page while at least half the remaining bytes (rounded down) stay on the first. Packing affects byte-for-byte replay, so the bit is mandatory for this policy. Sparse deletion may leave a partially occupied page. There is no freelist.

The primary tree keeps tombstones for history. A bounded overlay holds up to 512 frames, 512 KiB of frame bytes and 512 commits in a packed file. The original layout allows 512 frames, 256 KiB and 64 commits. To open a longer overlay the reader fetches a bounded window just before its tip and follows validated parent pointers. Interleaved groups outside the window are read separately. The next edit that crosses any cap folds the entire overlay into a new root. A declared scalar index forces a fold on each edit. The optional secondary tree stores a hash plus ID and always checks the candidate's actual scalar. Strings use decoded equality, numbers use their validated lexeme. Absent and nonscalar fields are omitted. Each branch inherits its selected commit's declaration.

END2 binds generation, revision, offsets, row and overlay sizes, prior seal CRC, logical and page-run CRCs, pointers to tip, parents and three roots, active branch and field names, padding and a final CRC. A data commit's tip is its own seal. For a scoped write the source string names the alternate branch and the tip slot retains the active view (1 for an empty active view). Its new seal shadows the alternate's older catalog entry until another publication materializes that pointer. This avoids cyclic checksumming and a global branch switch. Other commands point at the existing commit. The active branch is implicit. The catalog indexes inactive branches and snapshots separately. Pinning a snapshot copies only a bounded catalog path and one seal, with no row copies or overlay flush. Work is independent of document count and logarithmic in reference count, with a fixed maximum tree height. Names are 1–96 UTF-8 bytes with NUL, CR, LF and colon excluded. Creation never replaces another reference. Empty snapshots point to revision zero.

## Verification, transfer and recovery

- Fast open checks the header, selected slot, latest seal and bounded overlay. It validates pages and rows on the traversed path. A shadowed or unrelated record can be corrupt while a current read succeeds.
- `verify` rebuilds all commands, typed frames, previous links, trees, catalog, seals and both slots in sequence and compares the bytes. A damaged committed value, invalid ancestry or unknown feature is an error. This costs a full replay.
- `dump DB --output ARCHIVE` writes a verified stream of logical commands only. BDMP2 + CR LF SUB, original 64-byte header, logical records, DONE + u64 length before DONE + CRC of the preceding stream. Format 1 contributes its original rows. `load NEW_DB ARCHIVE` validates the envelope, reconstructs the file and verifies it before publishing an exclusive new name. The archive is versioned to this deterministic layout. JSONL export is a separate interchange view.
- `recover DB --output NEW_DB` replays to a private temporary file and never changes the source. It can rebuild damaged derived pages or a bad slot. After verifying the newest valid root, replay can retain one fully sealed unpublished group. It discards incomplete or corrupt trailing bytes. A gap between valid slot generations is recoverable only through full replay. A published end beyond EOF, bad committed value CRC or damaged published seal fails closed by default.
- `recover DB --output NEW_DB --fallback-slot` explicitly permits rollback on corruption. The older slot must be valid and its entire prefix must replay through its own seal. The result excludes everything after that boundary and [reports the discarded generation](durability.md#inspection-and-recovery).
- `repair DB [--backup PATH]` uses the same reconstruction. A changed file first gets a synchronized byte-for-byte backup (default `DB.bak`), then atomic replacement of this pathname. Existing outputs and backups are never overwritten. The engine refuses repair if the locked descriptor reports zero or multiple hard links. A healthy file is left in place. Format 1 repair only handles its known torn suffix.

[Native tests](../src/publication_tests.blood) exercise both barriers and root publication. [Process tests](../tests/test_v2.py) include independently encoded frames, identical-size divergent file copies, stale pages, damaged history, restart, migration, and a real process kill. See also [the v0 failure model](durability.md).
