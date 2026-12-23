# BloodDB

BloodDB stores versioned JSON, text and bytes in a single local file. Fork a branch for an edit, compare it with the original, resolve conflicts and merge it. Snapshots preserve earlier views. An optional module puts embeddings and directed links through the same review process.

**v0.4.1 experimental · private Mac build.** The storage engine, CLI, merge logic and search are written in [Blood 0.0.19](https://github.com/anomalyco/blood/releases/tag/v0.0.19). The compiler is pre-alpha. The tested host is an Apple M4 running macOS 26.6.2 arm64 on APFS. Keep a separate backup. Public release is pending owner review.

## Run locally

Run from the checkout with Xcode command line tools and Python 3 (tested with 3.14.5). Skip bootstrap if the pinned toolchain already exists here.

```sh
make bootstrap    # one time, installs in build/toolchain
make build
./build/blooddb --version
make demo-memory
```

[Bootstrap](scripts/bootstrap-macos.sh) checks pinned digests for the installer, checksum list, archive and executable. [Native builds](scripts/build-native.sh) use an isolated compiler store. `make demo` runs both the [history walkthrough](examples/demo_walkthrough.sh) and the [agent example](examples/agent_memory.py) in temporary directories.

## Review a change

Use a fresh filename and stop on error. Here two writers change different fields on the same key. The first merge preview reports a conflict. The second merges independent top-level JSON fields and checks that neither reviewed head has moved.

```sh
set -e
b=./build/blooddb
db=notes.bdb
"$b" init "$db"
"$b" put "$db" task '{"state":"open","owner":"Sam"}'
"$b" snapshot "$db" create original
"$b" branch "$db" create writer --snapshot original
"$b" put "$db" task '{"state":"open","owner":"Jo"}' --branch writer
"$b" put "$db" task '{"state":"done","owner":"Sam"}'
"$b" diff "$db" main writer --values
"$b" merge "$db" writer --dry-run
"$b" merge "$db" writer --json-fields --if-head 5 --if-source 4
"$b" get "$db" task
"$b" get "$db" task --snapshot original
"$b" verify "$db"
```

The current task is now `{"owner":"Jo","state":"done"}`. The original still belongs to Sam and is open. The numbers 5 and 4 are file-local commit IDs from this example. In an application take `ours` and `theirs` from the preview. [Branches, merge and retention](docs/branches.md) covers conflicting edits, deletion, ancestry and stale writes.

## Store several values together

```sh
"$b" batch "$db" --atomic <<'JSONL'
{"op":"put","id":"draft/body","text":"Local notes"}
{"op":"put","id":"draft/blob","base64":"AAH/"}
{"op":"put","id":"draft/meta","doc":{"state":"draft"}}
JSONL
"$b" scan "$db" --keys --prefix draft/
"$b" get "$db" draft/body --raw
printf '\n'
"$b" index "$db" create --field state
"$b" find "$db" --field state --eq '"done"'
"$b" history "$db" task
"$b" restore "$db" task --rev 1
"$b" verify "$db"
```

`restore` appends a new revision. A revision number bounds the history of the selected branch. A commit can group many revisions. Ordinary `batch` accepts reads and commits each edit independently. `batch --atomic` publishes its writes together and rejects reads. `import DB FILE --id-field id` inserts JSONL objects in groups and can leave a committed prefix. See [commands and limits](docs/semantics.md) or `./build/blooddb --help`.

## Build for other hosts

| Goal | Command | Result |
| --- | --- | --- |
| Embed in C or Python on macOS | `make bindings` | Generated header, static and dynamic libraries, [Python adapter](bindings/python/blooddb.py) |
| Use JavaScript in Node or Chrome | `make wasm` | `build/blooddb.wasm` and self-contained `build/playground.html`, open directly from disk |
| Keep vectors and links with documents | `./build/blooddb init memory.bdb --memory` | [Exact cosine search and directed edges](docs/memory.md) across the same snapshots and branches |

The [embedding guide](docs/embedding.md) covers LLVM 22 and LLD for WebAssembly, examples and ABI error handling. The browser has one in-memory volume limited to 64 MiB. Save the file before closing. The application supplies embeddings. Search scans the selected vectors locally.

## Persistence and migration

- [Format 2](docs/format-v2.md) uses immutable 4 KiB pages, a bounded edit overlay and alternating publication slots. Normal reads check the selected paths. Use `verify DB` for a full replay. Use `recover DB --output NEW_DB` to reconstruct a separate file. `repair DB` makes a backup before replacing a changed file.
- `dump DB --output ARCHIVE` followed by `load NEW_DB ARCHIVE` transfers full history, including snapshots and branches. This also migrates [v0.1 files](docs/file-format.md). Opening an existing file preserves its layout. JSONL export is for interchange. `compact DB --output NEW_DB` can change commit IDs. `--keep-last N` additionally discards history under [strict conditions](docs/branches.md#compaction-and-retention).
- Cooperative readers use shared locks. Mutations and batch sessions take one exclusive lock. Contention fails immediately. The default durable mode requests Stable sync before and after slot publication. Buffered mode skips sync. [Fault tests](docs/durability.md) cover simulated crashes and process termination. Physical power loss remains untested.
- Work in a trusted directory. Stored data, histories, dumps and backups are plaintext. Deletion leaves history. Checksums detect accidental damage. See [security and resource limits](docs/security-model.md).

## Check the build

```sh
make test             # native tests, CLI and oracle, differential scenarios
make test-all         # adds indexed histories, C, Python and Node WebAssembly
make test-playground  # optional, Chrome and Playwright setup in docs/embedding.md
make sanitize         # optional, LLVM 22 for AddressSanitizer
make benchmark        # M4 storage and SIMD, several GiB free
make benchmark-memory
make benchmark-history
```

- [Validation record](docs/validation.md) · [Measured costs on M4](benchmarks/results/v041.md) · [Method](docs/benchmark-methodology.md)
- [Source map](src/README.md) · [Architecture](docs/architecture.md) · [Path C decision](docs/decisions/ADR-006-embedded-versioned-evolution-path-c.md)
- [Compiler audit](research/blood-capabilities.md) · [Vector readiness](research/vector-readiness.md) · [Roadmap and open questions](docs/roadmap-and-open-questions.md)
