# Private v0.1 verification record

Local run on 2026-12-23 (Moscow time), Apple M4, macOS 26.6.2 arm64, APFS. The production sources are at `ca4f9ce`, with additional tests at `60d4e7b` and an isolated build at `817e5d9`. Benchmark tooling is separate from the database. The native CLI was built with Blood 0.0.19 from the [pinned release](../research/blood-capabilities.md). The executable linked only to libSystem according to `otool -L`.

## Reproduce

```sh
make bootstrap    # fresh checkout
make probes
make test
make sanitize     # optional diagnostic builds, needs LLVM 22 for ASan
make demo
make benchmark    # long-running comparison, run on an idle Mac
```

## G2 results

| Check | Result | Scope |
|---|---|---|
| `blood check` and `blood lint` | Passed, zero lint findings | Application package and native tests |
| `blood test --engine native` | 10 passed | Pure framing, JSON, storage, short I/O, failed sync, recovery and simulated restarts |
| Python unittest discovery | 32 passed | 16 [oracle tests](../tests/test_oracle.py) and 16 [compiled CLI tests](../tests/test_cli.py) |
| [Golden operations](../reference/conformance.py) | 35 steps per pass | Three scenarios covering history and restore, deletion and revival, and import errors |
| Differential operations | 3,000 matched | 1,000 operations each for seeds 13, 42 and 129. Compares normalized result objects with the Python model. |
| Batch JSON acceptance | 9,500 matched | Seed 99. 5,000 decimal exponent samples and 4,500 single-byte mutations. Compares acceptance and revision progression. Part of the CLI suite. |
| File fault injection | Passed | 26 service boundaries for mutations, 15 for recovery, 16 simulated restarts per boundary. Additional 32 failed-sync restart seeds. |
| Diagnostic builds | 16 CLI tests passed in each build | LLVM 22.1.8 AddressSanitizer and the compiler's UBSan build. See [coverage limits](security-model.md). |
| Demo walkthrough | Passed | Import five events, update a key at revisions 6 and 7, restore 6 as revision 8, retain all three versions, query through batch, recover a deliberately truncated copy byte-for-byte through revision 7 and export the original. |

The CLI suite also covers UTF-8 byte sorting, distinct composed and decomposed IDs, paths with spaces and Cyrillic characters, symlink rejection and hard-link aliases. The demo refused to reinitialize an existing file without changing its digest.

Counts overlap where a single test loops over many inputs. The oracle checks document semantics. The independent [wire encoder](../tests/wire.py) and byte fixtures check framing. A real temporary child is terminated during buffered import. Both the surviving file and the recovered prefix are compared with expected bytes. See the [fault matrix](durability.md) for precise guarantees.

## Build identity

On this Mac the existing Blood 0.0.19 store produced a 417,604-byte executable and a fresh store produced a 434,116-byte executable from the same package and sources. Repeating the build with two new `--db` directories reproduced the clean result. A compile using the existing store reproduced the first result. Both passed conformance. The compiler-internal reason for the code generation difference is unknown.

[The build script](../scripts/build-native.sh) now scopes a fresh temporary store to each executable build. Two independent Git archive extractions, each with a separate installation from the pinned local release archive, produced the same bytes as `make build` in the working directory. This is a local check on the pinned host and compiler. It does not establish cross-host or upstream compiler reproducibility.

## G3 checks on this Mac

All three recorded phases used the same executable (SHA-256 `8b4d202388ae4802ab646f0870b987a22628b4d4c568da23ea37b22318b8f43c`). The measured source hashes match this checkout. Running the summary generator again reproduced both output files byte-for-byte. The native and Python measurements use synthetic seed-42 data. The normalized B2 projection, B3 lookup, B4 history and B4 as-of results also matched the corresponding stored digests in the [December 13 baseline](../benchmarks/results/standard_latest.json). The current CLI and the native SQLite comparator produced matching normalized full histories for both 100k streams.

An exploratory sync matrix overlapped with development work and a separate period of sustained disk activity. Its slowest observed durable 10k run exceeded 100 seconds. That entire pilot used an earlier executable. A subsequent run on the development store is preserved in commit `6949b0e`. The recorded series uses the same final executable for all phases, with tests completed before timing and no individual outliers removed.

## Remaining limits

- Physical loss of power, a failing SSD, uncooperative writers and other operating systems have not been tested.
- The Apple Clang 17 AddressSanitizer runtime stalled during initialization before main. `make sanitize` scopes Homebrew LLVM 22 to the ASan build. The ordinary executable still uses the default compiler.
- Checksums cannot detect exact truncation at a valid record boundary. A failed write or a lost acknowledgement requires checking the reopened file before retrying.
- The [G3 measurements](../benchmarks/results/native_summary.md) include startup, full replay, and the per-record sync cost. The next index design must keep an explicit full verification path.
- Public alpha approval is pending. No data migration from future formats, transaction protocol, snapshots, branches or production durability guarantee is included.
