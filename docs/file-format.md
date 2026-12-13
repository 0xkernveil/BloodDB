# BloodDB Storage File Format v0

> **Status: `DRAFT (Hardened Post-Audit)` — Pending Stage B Blood Capability Spike (`G1`).**  
> Do **not** generate golden binary test fixtures or implement production decoders until Stage B confirms Blood's integer/byte-buffer primitives and CRC32C availability, after which this document will be promoted from `DRAFT` to `LOCKED v0`.

---

## 1. Design Principles

1. **Explicit Wire Layout:** Never dump raw in-memory structs or rely on Blood compiler memory layout stability.
2. **Byte Order:** All multi-byte integers are **unsigned little-endian** (`u16`, `u32`, `u64`).
3. **Header-Protected Self-Framing Records:** Every record header is protected by its own `header_crc32c` **before** the decoder trusts `id_len`, `payload_len`, or `total_frame_len`, followed by a full-frame `frame_crc32c` over header + ID + payload.
4. **Single Locked Checksum Algorithm:** **CRC32C (Castagnoli)** (`"123456789"` → `0xe3069283`) is the sole v0 checksum algorithm (4-byte little-endian `u32`).
5. **Full Validated UTF-8 JSON Bytes per Revision in v0:** Store the exact validated UTF-8 JSON bytes of each `PUT` revision (no silent re-serialization).
6. **Bounded Pre-Allocation:** Never allocate a buffer from untrusted file lengths before verifying `header_crc32c`, hard limits, and `record_offset + total_frame_len <= file_size`.
7. **No Mutable File Header Fields:** Never store mutable `latest_rev` in the 64-byte file header (avoids in-place header overwrite/recovery hazards).

---

## 2. File Header (Fixed 64 Bytes, Offset `0..64`)

| Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `0` | 8 | `[u8; 8]` | `magic` | Exact 8-byte binary sentinel: `42 4C 44 42 0D 0A 1A 0A` (`"BLDB\r\n\x1a\n"`). |
| `8` | 2 | `u16` | `format_version` | `1` for v0 wire format. Unknown versions MUST fail with `ERR_UNSUPPORTED_VERSION`. |
| `10` | 2 | `u16` | `header_size` | Must equal `64`. |
| `12` | 4 | `u32` | `required_features` | Bitfield of decoder features required to read this file (`0` in v0). Any unknown non-zero bit → `ERR_UNSUPPORTED_VERSION`. |
| `16` | 1 | `u8` | `checksum_algo` | `1 = CRC32C (Castagnoli)`. Any other value → `ERR_UNSUPPORTED_VERSION`. |
| `17` | 16 | `[u8; 16]` | `database_uuid` | Random 128-bit database identity assigned at `init` (used to bind future P1 checkpoints safely to this exact DB file). |
| `33` | 27 | `[u8; 27]` | `reserved` | Zero-filled (`0x00`). Non-zero bytes in v0 → `ERR_UNSUPPORTED_VERSION`. |
| `60` | 4 | `u32` | `header_crc32c` | CRC32C over bytes `0..60`. |

### Exact File Header Validation Order
1. Verify `file_size >= 64` (else `ERR_CORRUPT`).
2. Verify `magic == 42 4C 44 42 0D 0A 1A 0A` (else `ERR_CORRUPT`).
3. Verify `CRC32C(bytes[0..60]) == header_crc32c` (else `ERR_CORRUPT`).
4. Verify `format_version == 1`, `header_size == 64`, `required_features == 0`, `checksum_algo == 1`, and `reserved == [0; 27]` (else `ERR_UNSUPPORTED_VERSION`).

---

## 3. Record Frame Layout (Appended Sequentially From Offset `64`)

Every record starts at exact byte offset `record_offset >= 64` (packed, zero hidden padding).

### 3.1. Record Header (Fixed 40 Bytes)

| Rel. Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `0` | 4 | `[u8; 4]` | `frame_magic` | `0x52 0x45 0x43 0x31` (`"REC1"`). |
| `4` | 1 | `u8` | `record_type` | `1 = PUT`, `2 = TOMBSTONE` (P0). Reserved for P1: `3 = PUT_REF` (direct ref to an earlier `PUT` frame, never chained), `4 = SNAPSHOT` (named read-only revision marker). |
| `5` | 1 | `u8` | `record_flags` | `0` in v0. Non-zero → `ERR_UNSUPPORTED_VERSION`. |
| `6` | 2 | `u16` | `reserved` | Must be `0`. |
| `8` | 8 | `u64` | `revision` | Global monotonic 1-based revision number (`1, 2, ...`). Overflow past `u64::MAX` returns `ERR_LIMIT_EXCEEDED`. |
| `16` | 8 | `u64` | `prev_offset` | Absolute file offset of the previous record for this same `doc_id`, or `0` if this is the first record for `doc_id`. Invariant: if `prev_offset != 0`, then `64 <= prev_offset < record_offset`. |
| `24` | 4 | `u32` | `id_len` | Byte length of `id_bytes`. Invariant: `1 <= id_len <= 256`. |
| `28` | 4 | `u32` | `payload_len` | Byte length of `payload_bytes`. For `PUT`: `2 <= payload_len <= 16_777_216`. For `TOMBSTONE`: MUST be `0`. |
| `32` | 4 | `u32` | `total_frame_len` | Checked total length: MUST equal `40 + id_len + payload_len + 4`. |
| `36` | 4 | `u32` | `header_crc32c` | CRC32C over record header bytes `0..36`. Validated **before** trusting `id_len`/`payload_len`/`total_frame_len`. |

### 3.2. Variable Body + Full-Frame Checksum Trailer

| Rel. Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `40` | `id_len` | `[u8]` | `id_bytes` | Valid UTF-8 document ID (`1..=256` bytes, no `\x00`, `\r`, `\n`). |
| `40 + id_len` | `payload_len` | `[u8]` | `payload_bytes` | Valid UTF-8 JSON object bytes for `PUT`; empty (`0` bytes) for `TOMBSTONE`. |
| `40 + id_len + payload_len` | 4 | `u32` | `frame_crc32c` | CRC32C over bytes `0 .. (40 + id_len + payload_len)`. |

**Exact Record Size Bounds:**
- Total record size: `44 + id_len + payload_len` bytes.
- Minimum valid `TOMBSTONE` record size (`id_len = 1, payload_len = 0`): **45 bytes**.
- Minimum valid `PUT` record size (`id_len = 1, payload_len = 2` for `{}`): **47 bytes**.

---

## 4. Validation & Replay Invariants

A byte range is promoted to `ValidatedRecord` **only after** ALL checks pass in strict order:

1. Header bytes available (`record_offset + 40 <= file_size`) — otherwise evaluate truncated-header rule in Section 5.
2. `frame_magic == "REC1"` and `CRC32C(header[0..36]) == header_crc32c`.
3. `record_flags == 0`, `reserved == 0`, and `record_type in {1, 2}` (unknown recognized-range flags/types → `ERR_UNSUPPORTED_VERSION`; invalid garbage → `ERR_CORRUPT`).
4. `1 <= id_len <= 256`; if `PUT` then `2 <= payload_len <= 16_777_216`; if `TOMBSTONE` then `payload_len == 0`.
5. Checked arithmetic: `40 + id_len + payload_len + 4 == total_frame_len`.
6. File-size check: `record_offset + total_frame_len <= file_size` (if not, classified as `TORN_TAIL` per Section 5).
7. Full-frame checksum: `CRC32C(frame[0 .. total_frame_len - 4]) == frame_crc32c` (mismatch on a complete frame is **always `ERR_CORRUPT`**, NEVER `TORN_TAIL`).
8. UTF-8 validation of `id_bytes` (no NUL/CR/LF) and JSON object validation of `payload_bytes` (on `verify` / read; configurable fast-open vs strict-verify clearly documented).
9. **Log Replay Semantic Invariants (enforced sequentially during open):**
   - First record in the file MUST have `revision == 1`; every subsequent record MUST have `revision == prev_global_rev + 1` (no gaps, no overflow).
   - For the first seen record of a `doc_id`: `prev_offset == 0` AND `record_type == PUT` (a document's history MUST NOT begin with a `TOMBSTONE`).
   - For any subsequent record of a `doc_id`: `prev_offset == index[id].latest_offset` and `64 <= prev_offset < record_offset`.
   - Two consecutive `TOMBSTONE` records for the same `doc_id` are **forbidden** (`ERR_CORRUPT`).
   - When walking `prev_offset` backward during `history` or `get --rev`, verify strict decrease of both `offset` and `revision` plus `target.id == id`, with provable hop ceiling `<= latest_rev` (never arbitrarily cutting off valid long history).

---

## 5. Conservative Classification: `CLEAN` vs. `TORN_TAIL` vs. `ERR_CORRUPT`

A single-file log **cannot** determine whether a corrupted *complete* last record was previously confirmed and synced before bit-rot occurred. Therefore classification MUST be strictly conservative:

| Observed Condition at `offset < file_size` | Classification | Exit Code | Notes |
|---|---|---:|---|
| `offset == file_size` (exact record boundary) | `CLEAN` | `0` | Normal healthy DB. |
| Remaining bytes `< 40` AND available prefix bytes (`min(rem, 4)`) match `"REC1"` prefix (or zero-padded partial header write) | `TORN_TAIL` | `4` | Structurally incomplete trailing header. Cause (crash vs truncation) cannot be proved from one file. |
| Valid 40-byte header (`frame_magic == "REC1"`, valid `header_crc32c`, valid lengths/bounds), AND `offset + total_frame_len > file_size` | `TORN_TAIL` | `4` | Structurally incomplete trailing body/trailer. |
| Complete frame (`offset + total_frame_len <= file_size`) with bad `frame_crc32c` | **`ERR_CORRUPT`** | `4` | **NEVER downgraded to `TORN_TAIL`** — prevents silently rolling back a previously confirmed revision! |
| Invalid `frame_magic`, failed `header_crc32c` on `>= 40` remaining bytes, inconsistent lengths, or any replay/chain violation | **`ERR_CORRUPT`** | `4` | Hard integrity error. |
| Unknown `format_version`, `required_features`, `record_flags`, or `checksum_algo` | **`ERR_UNSUPPORTED_VERSION`** | `4` | Requires newer decoder. |

### Fundamental Single-File Limitation (Documented Explicitly)
If external filesystem/disk damage truncates a `.bdb` file **cleanly on an exact record boundary** (dropping complete revision `N` cleanly back to the end of `N-1`), a single-file append-only log without an external anchor cannot detect that truncation. Documenting this honestly in P0 avoids false durability promises.

---

## 6. Stage B Lock-In Checklist

Before promoting this document from `DRAFT` to `LOCKED v0`:
- [ ] Verify Blood stdlib CRC32C or pure-Blood CRC32C throughput & test vector (`C19`, now P0).
- [ ] Verify Blood file-locking & atomic rename primitives (`C18`, now P0).
- [ ] Verify Blood byte-buffer / slice ergonomics for fixed 40-byte record headers.
- [ ] Generate binary golden fixtures (`tests/fixtures/binary/`) and codec round-trip / corruption tests covering every row of Section 5.
