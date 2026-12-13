# BloodDB Storage File Format v0

> **Status: `DRAFT` — Pending Stage B Blood Capability Spike (`G1`).**  
> Do **not** generate golden binary test fixtures or implement production decoders until Stage B confirms Blood's integer/byte-buffer primitives and checksum availability, after which this document will be promoted from `DRAFT` to `LOCKED v0`.

---

## 1. Design Principles

1. **Explicit Wire Layout:** Never dump raw in-memory structs or rely on Blood compiler memory layout stability.
2. **Byte Order:** All multi-byte integers are **unsigned little-endian** (`u16`, `u32`, `u64`).
3. **Self-Framing Append-Only Records:** Every record carries explicit lengths and a checksum covering the entire record envelope + key + payload.
4. **Full JSON per Revision in v0:** Store the full validated UTF-8 JSON bytes of each `PUT` revision. Delta compression / content-addressed blobs are explicitly deferred until real write-amplification measurements justify added complexity.
5. **Bounded Pre-Allocation:** Never allocate a buffer purely from an untrusted length field in the file; always validate `offset + header + id_len + payload_len + trailer <= file_size` and `<= hard_limit` before allocating.

---

## 2. File Header (Fixed 64 Bytes, Offset `0..64`)

| Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `0` | 8 | `[u8; 8]` | `magic` | Exact ASCII + version bytes: `b"BLDB\x00\x00\x00\x00"` (or `b"BLOODDB\0"` — lock exact 8 bytes at G1; tentative: `42 4C 44 42 0D 0A 1A 0A`, PNG-style binary corruption sentinel) |
| `8` | 2 | `u16` | `format_version` | `1` for v0 wire format. Unknown versions MUST fail with `ERR_UNSUPPORTED_VERSION`. |
| `10` | 2 | `u16` | `header_size` | `64` (allows clean validation). |
| `12` | 4 | `u32` | `flags` | Bitfield; `0` in v0. Reserved bits non-zero → reject with `ERR_UNSUPPORTED_VERSION`. |
| `16` | 1 | `u8` | `checksum_algo` | `1 = CRC32C (Castagnoli)` (preferred), `2 = CRC32 (IEEE)` (fallback if Stage B favors it). Lock exact single algo at G1. |
| `17` | 43 | `[u8; 43]` | `reserved` | Zero-filled (`0x00`). |
| `60` | 4 | `u32` | `header_checksum` | Checksum over bytes `0..60`. |

---

## 3. Record Frame Layout (Appended Sequentially From Offset `64`)

Every record starts at `record_offset >= 64` (aligned or packed; v0 uses exact packed byte offsets with no hidden padding).

### 3.1. Record Header (Fixed 36 Bytes)

| Rel. Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `0` | 4 | `[u8; 4]` | `frame_magic` | `0x52 0x45 0x43 0x31` (`"REC1"`). Distinguishes record start from zero-filled/garbage trailing bytes. |
| `4` | 1 | `u8` | `record_type` | `1 = PUT`, `2 = TOMBSTONE` (P0). Reserved for P1: `3 = PUT_REF` (optional zero-copy / CAS payload reference), `4 = SNAPSHOT` (O(1) named read-only revision marker). Unrecognized types in P0 → `ERR_CORRUPT` / `ERR_UNSUPPORTED_VERSION`. |
| `5` | 1 | `u8` | `record_flags` | `0` in v0. Non-zero → `ERR_UNSUPPORTED_VERSION`. |
| `6` | 2 | `u16` | `reserved` | Must be `0`. |
| `8` | 8 | `u64` | `revision` | Global monotonic 1-based revision number (`1, 2, ...`). |
| `16` | 8 | `u64` | `prev_offset` | Absolute file offset of the previous record for this same `doc_id`, or `0` if this is the first record for `doc_id`. Invariant: if `prev_offset != 0`, then `64 <= prev_offset < record_offset`. |
| `24` | 4 | `u32` | `id_len` | Byte length of `id_bytes`. Invariant: `1 <= id_len <= 256`. |
| `28` | 4 | `u32` | `payload_len` | Byte length of `payload_bytes`. For `PUT`: `2 <= payload_len <= 16_777_216`. For `TOMBSTONE`: MUST be `0`. |
| `32` | 4 | `u32` | `total_frame_len` | Redundant checked total length: MUST equal `36 + id_len + payload_len + 4`. Guards against corrupted lengths before reading body. |

### 3.2. Variable Body + Checksum Trailer

| Rel. Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `36` | `id_len` | `[u8]` | `id_bytes` | Valid UTF-8 document ID (no `\x00`, `\r`, `\n`). |
| `36 + id_len` | `payload_len` | `[u8]` | `payload_bytes` | Valid UTF-8 JSON object bytes for `PUT`; empty (`0` bytes) for `TOMBSTONE`. |
| `36 + id_len + payload_len` | 4 | `u32` | `checksum` | Checksum over all preceding record bytes `0 .. (36 + id_len + payload_len)`. |

**Total record size:** `40 + id_len + payload_len` bytes.

---

## 4. Validation Rules on Decode & Replay

A byte slice is promoted to `ValidatedRecord` **only after** ALL checks pass in order:

1. Remaining bytes in file `>= 40` (minimum possible record size).
2. `frame_magic == "REC1"`.
3. `record_type in {1, 2}`, `record_flags == 0`, `reserved == 0`.
4. `1 <= id_len <= MAX_ID_BYTES (256)`.
5. If `record_type == PUT`: `2 <= payload_len <= MAX_DOC_BYTES (16 MiB)`. If `record_type == TOMBSTONE`: `payload_len == 0`.
6. Checked arithmetic (no overflow): `computed_total = 36 + id_len + payload_len + 4 == total_frame_len`.
7. Bounds check: `record_offset + total_frame_len <= file_size`.
8. Checksum match: `compute_checksum(record_bytes[0 .. total_frame_len - 4]) == checksum`.
9. UTF-8 validation of `id_bytes` (no NUL/CR/LF) and (on full verify / read) JSON object validation of `payload_bytes`.
10. Chain & monotonicity checks (during log scan / history walk):
    - `revision == expected_next_revision` (during open scan).
    - `prev_offset == 0` iff this is the first seen record for `id_bytes`; otherwise `prev_offset == index[id].latest_offset` and `64 <= prev_offset < record_offset`.
    - When walking `prev_offset` backward during `history(id)` or `get(id, rev)`, verify the target record's `id_bytes == id` and `target.revision < current.revision` (prevents corrupted pointer loops; max chain hop check).

---

## 5. Torn Tail vs. Mid-File Corruption Distinction

During sequential open scan at `offset < file_size`:

- **Case A — Truncated tail:** `offset + 40 > file_size`, OR header parses plausibly (`frame_magic == "REC1"`) and `offset + total_frame_len > file_size`, OR checksum fails on the **final trailing bytes** with no valid subsequent frame.
  - Classified as **`TORN_TAIL`** at `valid_end_offset = offset`.
  - Read-only queries may inspect the valid prefix (with explicit warning on stderr, or strict refusal if `--strict` is set; exact default behavior documented in `docs/durability.md`).
  - Mutating commands (`put`/`delete`/`restore`/`import`) MUST refuse to append over a torn tail until explicit `repair` is run (prevents burying corrupt bytes in the middle of the file!).
- **Case B — Mid-file corruption:** Invalid `frame_magic`, checksum mismatch, broken `revision` sequence, or broken `prev_offset` occurring while valid data remains after it (or corruption inside the 64-byte file header).
  - Classified as **`CORRUPT_MIDFILE`** (`ERR_CORRUPT`, exit code `4`).
  - Never silently truncated or ignored.

---

## 6. Stage B Lock-In Checklist

Before promoting this document from `DRAFT` to `LOCKED v0`:
- [ ] Confirm Blood stdlib checksum module (choose single `checksum_algo`: CRC32C preferred, else pure-Blood CRC32C).
- [ ] Confirm Blood byte-buffer / slice API ergonomics for fixed 36-byte headers and little-endian encoding.
- [ ] Freeze exact 8-byte file header `magic` (`42 4C 44 42 0D 0A 1A 0A`).
- [ ] Generate binary golden fixtures (`tests/fixtures/binary/`) and codec round-trip / fuzz-corpus tests.
