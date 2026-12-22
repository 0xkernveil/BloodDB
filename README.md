# BloodDB

Store JSON documents in one local file. Read any earlier revision, inspect a document's history, or restore an old value as a new revision. The CLI and storage engine are written in Blood. There is no daemon.

**Experimental v0.1, private local build.** Tested on macOS 26.6.2 arm64 with [Blood 0.0.19](https://github.com/anomalyco/blood/releases/tag/v0.0.19), a pre-alpha compiler. Use disposable data or keep a separate backup. Public release requires owner review.

## Try it on an Apple Silicon Mac

The local build uses the Xcode command line tools and Python 3.14.5. Run these commands from the checkout.

```sh
make bootstrap    # one-time verified install inside build/toolchain
make build
make demo         # creates and removes a temporary database
```

[Bootstrap](scripts/bootstrap-macos.sh) checks pinned SHA-256 digests for the installer, release checksum list, archive and installed executable. It leaves shell profiles and the system installation alone. `make build` uses a fresh [compiler store](scripts/build-native.sh) so development history does not affect the executable on the tested Mac. If this checkout already has the toolchain, start with `make demo`. It shows a restore, two lookups on one open session and recovery of a temporary damaged copy.

## Undo an edit without losing history

Use a new filename for this example. Stop if `init` reports an existing file.

```sh
db=./build/blooddb
"$db" init notes.bdb
"$db" put notes.bdb todo '{"status":"open"}'
"$db" put notes.bdb todo '{"status":"done"}'
"$db" get notes.bdb todo --rev 1
"$db" restore notes.bdb todo --rev 1
"$db" history notes.bdb todo
```

On a fresh file the restore returns `{"id":"todo","rev":3,"op":"restore","restored_from_rev":1}`. Revision 2 remains readable. Revisions are global to a file. `get --rev 8` returns the last value of that ID at or before revision 8. A deletion makes the value absent until a new put or restore.

## Work with many documents

A standalone invocation verifies the entire file and builds an in-memory index. Use `batch` for repeated operations. It keeps one open handle and emits one response per nonblank JSONL request.

```sh
./build/blooddb batch notes.bdb <<'JSONL'
{"op":"get","id":"todo"}
{"op":"delete","id":"todo"}
{"op":"get","id":"todo"}
{"op":"restore","id":"todo","rev":1}
JSONL
```

The third request returns `ERR_NOT_FOUND` inline. The fourth still runs. Each mutation commits independently. For a large object use `put notes.bdb todo --stdin` or `--file path.json`.

```sh
./build/blooddb import notes.bdb tests/fixtures/tiny_events.jsonl --id-field id
./build/blooddb export notes.bdb --format jsonl
./build/blooddb export notes.bdb --format jsonl --all-revisions
```

Import reads raw objects with a top-level string ID field. Export writes envelopes containing the ID, revision and document. Feeding those envelopes back into import would change the data. Keep a copy of the closed database for a full backup.

## Storage contract

- IDs are 1–256 UTF-8 bytes. Documents are JSON objects up to 16 MiB, nested at most 64 levels. Duplicate keys, invalid Unicode and unsupported numeric values are rejected. Standalone `get` and `restore` preserve the original document bytes. JSONL output replaces physical CR and LF whitespace with spaces.
- Each record has two CRC32C checksums. Opening checks every record and its revision chain. An incomplete final frame blocks ordinary operation. Run `./build/blooddb recover notes.bdb --output recovered.bdb` to copy only the verified prefix. It refuses to overwrite a file or discard a complete record with a bad checksum.
- The default `durable` mode requests Blood's Stable sync **on each write**. macOS can fall back from `F_FULLFSYNC` to `fsync`. Tests cover simulated crashes and process termination. Physical power loss remains untested.
- `./build/blooddb --durability buffered import notes.bdb data.jsonl --id-field id` omits sync. A crash can lose acknowledged buffered writes. An interrupted or invalid import can leave a committed prefix in either mode.
- Cooperative readers take shared locks. Writers and `batch` take an exclusive lock. Contention fails immediately. Use a trusted local directory. Data stays in plaintext and deleted documents stay in history.

The file grows with every change. Opening costs scale with total log bytes and the index scales with unique IDs. For multi-record transactions, secondary indexes, SQL or frequent single-command access to a large file, use SQLite. Snapshots, branches, general binary values and library bindings are [future work](docs/roadmap-and-open-questions.md).

## Verification

```sh
make probes       # compiler and service capability checks
make test         # check, lint, native, fault, golden and differential tests
make sanitize     # optional, LLVM 22 for AddressSanitizer
make benchmark    # macOS, Homebrew sqlite, clang, several GiB free, many syncs
```

- [Compiler evidence and both G1 decisions](research/blood-capabilities.md) · [Local verification record](docs/validation.md)
- [Source map](src/README.md) · [Architecture](docs/architecture.md) · [Path C](docs/decisions/ADR-006-embedded-versioned-evolution-path-c.md)
- [CLI and errors](docs/semantics.md) · [File format](docs/file-format.md) · [Durability](docs/durability.md) · [Security](docs/security-model.md)
- [Benchmark method](docs/benchmark-methodology.md) · [M4 measurements and caveats](benchmarks/results/native_summary.md)

[MIT](LICENSE). Independent project with no affiliation with Anomaly, OpenCode or the Blood language team.
