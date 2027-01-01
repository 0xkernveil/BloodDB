# BloodDB verification record

## v0.10.0-dev · 2027-01-01

Local Apple M4, macOS arm64, Blood 0.0.28 (compiler `43475fb3`, store `b6a0044a`), Python 3.14.5 with PyArrow 27.0.0, Node 22.22.3 and TypeScript 6.0.3. Base commit `9a69c55`.

- `make -j1 test-all test-mcp test-node-types` passed. Blood ran 59 tests, Python 248 including MCP, Studio 25 and the Node SDK 36. Blood check passed and lint reported zero findings. Static and dynamic C clients, the WASM exchange with 500 lookups, indexed history with 25,583 revisions and differential seeds 13, 42 and 129 at 1,000 steps each passed.
- [Feed tests](../tests/test_changes.py) exercised external commits, file replacement, branch isolation, resume, vectors, edges and deletes. [Bundle tests](../tests/test_bundle.py) checked SHA-256 independently, a one-bit payload mutation, mismatched base and head, dry run and review followed by a guarded merge. Temporary files and fixtures were synthetic.
- The [MCP module](../tests/test_mcp.py) passed 54 tests in each mode. In binary mode 47 cases exercised the standalone executable with an empty PATH. Seven tests still exercised Python-only behavior (directory scope, library loading, CLI fault injection and four Python session tests). The full pinned catalog matched all 31 schemas and annotations. The read-only catalog has 19 tools. These checks cover the tested protocol and workflows. They do not establish identical wording for every validation error.
- A separate build from v0.9.0 (`cf041c6`) produced a byte-identical public C header. [File exchange](../tests/cross_version.py) passed both ways including dump/load and compaction. [CLI compatibility](../tests/compat_v070.py) matched 77 byte-identical replies and both write directions on masks 39, 47, 55 and 63. [Native compatibility](../tests/compat_retrieval.py) matched 469 replies and 216 filtered scenarios. The v0.9.0 executable also verified and updated the file produced by the [bundle example](branches.md#branch-delta-bundles), then this build verified that write.
- All three generated Studio pages matched at 1,953,126 bytes (SHA-256 `9ace4c6a9e8bff3c1b150d380b2b7927a31fb88e61a976a8bb873f3b0f394f35`). The WASM digest was `2eb4d28a888337f2a97166181b1a9db967a76ea2018b92963873689afb222d43`. Studio used Node control stand-ins. No browser, Linux, Windows, sanitizer or power-loss checks ran for this build.

### Warm MCP round trips on Apple M4

Run `python3 benchmarks/run_mcp.py` after `make build bindings`. The [benchmark](../benchmarks/run_mcp.py) uses 512 synthetic notes and eight edges in one memory-enabled file. Each tool and server gets a fresh process, ten warm-ups and 80 timed calls. Time starts before writing the request and ends after reading its reply. It excludes process startup, client JSON encoding and decoding. The Python server uses its native session backend. SHA-256 of the serialized structured answers matched for every pair.

| Tool | Binary median (µs) | Python median (µs) | Binary p95 (µs) | Python p95 (µs) |
| --- | ---: | ---: | ---: | ---: |
| get | 21.96 | 50.10 | 22.79 | 71.08 |
| search | 54.71 | 117.73 | 65.42 | 160.75 |
| context, incoming edges | 84.54 | 243.13 | 97.38 | 266.08 |

These are local warm reads from one run. They do not measure write latency, cold startup, sustained throughput or remote clients.

## v0.9.0 local candidate · 2026-12-30

Apple M4, macOS 26.6.2 arm64, Blood 0.0.28 (store vintage `#b6a0044a`), Python 3.14.5, PyArrow 27.0.0, Node 22.22.3 and TypeScript 6.0.3. All three archives and their extracted compiler binaries were checked. Only the macOS compiler ran. The installer and manifest were pinned separately. Both dependencies resolved at Blood commit `c3b7430d145ebedb7248e0b92a86780d14c8c211`.

- `make -j1 test-all` using Python with PyArrow passed 55 Blood tests, 231 Python tests (including 46 MCP), 24 Studio tests and 30 Node SDK tests. Zero lint findings. Dynamic and static C clients, session refresh, WASM interchange with 500 lookups, indexed history with 25,583 revisions and three 1,000-step differential runs (13, 42, 129) passed. The separate MCP run and strict `make test-node-types` passed.
- [CLI compatibility](../tests/compat_v070.py) against a separate `3e335c6` build on Blood 0.0.25 matched 77 byte-identical replies and exchanged writes both ways on masks 39, 47, 55 and 63. No changes to the Format 2 codec. [Cross-library comparison](../tests/compat_retrieval.py) matched 469 replies (SHA-256 `c4d43bf37415b24fcac96f3a1b8d286984f5a3ca48d290cc031634829569fcaf`) and 216 filtered scenarios.
- `python3 tests/retrieval_fuzz.py` compared indexed sessions with one-shot scans across 125 edit rounds. All 500 replies matched byte for byte (SHA-256 `6c21d85244cdf8ce89a676d48b8dda60524049662c956d4ecdb901075f77ecfc`). Another local check compared 500 randomized searches with the independent Python ranking model.
- [Parquet tests](../tests/test_parquet.py) checked both magic strings and footer boundaries. PyArrow independently decoded the Thrift schema, metadata and data pages, including 1,102 snapshot rows split 512/512/78, alternate views, a historical prefix, empty output and oversized single-row groups.
- All three Studio pages were byte-identical at 1,861,902 bytes each (SHA-256 `1becaeda0ce2e88d6012d80cc04e07bef6d75a783d9e12e35fc6c075688db539`). The bundled WASM digest was `01885447a72c5122fad93e37b6d400470c030ded1d9a1ad8ace2caad845b0d7f`. Studio used Node control stand-ins. No browser, Linux, Windows, sanitizer or power-loss checks ran for this candidate.

### Retrieval on Apple M4

Both builds used Blood 0.0.28, the same Python adapter and synthetic inputs. The scan baseline came from `3e335c6`. The [raw measurements](../benchmarks/results/v090.json) record binary hashes, all samples and full answer digests. One warm-up preceded 31 timed calls per metric. Values are median milliseconds. The ratio divides scan time by indexed time. All seven output hashes matched.

| Workload | Scan | Indexed | Ratio | SHA-256 prefix |
| --- | ---: | ---: | ---: | --- |
| `lexical_first` | 3.739 | 5.062 | 0.74x | `b13d0d14baf2` |
| `lexical` | 1.704 | 0.223 | 7.64x | `b13d0d14baf2` |
| `lexical_unicode` | 1.515 | 0.230 | 6.59x | `198f53bf20f9` |
| `hybrid` | 3.566 | 1.450 | 2.46x | `ca0beef4839b` |
| `eval_32` | 3.789 | 1.443 | 2.63x | `6f541b73f149` |
| `context_one_hop` | 0.344 | 0.173 | 1.99x | `ced0521f8781` |
| `context_incoming` | 0.314 | 0.212 | 1.48x | `adc4fdd03dc3` |

The first lexical call includes creating and closing a new session on each round. It was 35% slower with index construction. Other cases reuse the session. Retrieval uses 2,048 documents and 2,048 vectors of dimension 128. The context cases include ranking on 1,024 documents with 24 edges at a pinned snapshot. They measure the complete call, so the incoming result includes lexical reuse. No cold filesystem or throughput claim follows from these timings.

To reproduce, build the baseline CLI and native library into `build/before` and the candidate into `build`. Use the candidate benchmark script for both.

```sh
python3 benchmarks/run_retrieval.py --rounds 31 --artifacts build/before --only lexical_first lexical lexical_unicode hybrid eval_32 --out build/scan.json
python3 benchmarks/run_retrieval.py --rounds 31 --only lexical_first lexical lexical_unicode hybrid eval_32 --compare build/scan.json --out build/index.json
python3 benchmarks/run_retrieval.py --rounds 31 --artifacts build/before --context native --incoming --out build/graph-scan.json
python3 benchmarks/run_retrieval.py --rounds 31 --context native --incoming --compare build/graph-scan.json --out build/graph-index.json
```

## v0.8.0-dev · Selective review and Studio gate fixes · 2026-12-28

Local checks of `6546780` on macOS 26.6.2 arm64 used Blood 0.0.25 (store vintage `#e480e909`), Python 3.14.5 and Node 22.22.3.

- `make -j1 test-all` passed 54 Blood, 218 Python, 22 Studio and 26 Node SDK tests with zero lint findings. Both C linkage modes, native sessions, the 500-lookup WASM exchange, three 1,000-step differential runs (13, 42, 129) and indexed history (25,583 revisions) passed. `make test-node-types` passed with TypeScript 6.0.3.
- `make -j1 sanitize` passed all 218 Python tests with each diagnostic CLI (ASan and UBSan). The native libraries and WASM were built separately without instrumentation.
- [CLI regressions](../tests/test_merge_gates.py) cover excluded vector updates, selected rewrites and duplicate or reversed disjoint pairs. A separate 60-case selection check left all 12 databases byte-identical. [Studio regressions](../tests/playground_guides.test.mjs) cover literal gate whitespace, equal-target overlap queries and field merges with empty gates.
- `make test-playground` passed in offline Chrome at 1536×1024, 390×844 and 320×640. All three generated pages matched at 1,846,496 bytes each (SHA-256 `293c69a7cea4c4efe5121be32ea6f3a8778ae1fbc295e327816aec767f5db98c`). The Format 2 source matched local main.

## v0.8.0-dev · Merge gates · 2026-12-28

Local checks at `2dbe928` ran on macOS 26.6.2 arm64 with Blood 0.0.25 (store vintage `#e480e909`), Python 3.14.5 and Node 22.22.3. Linux and Windows execution remain unverified for this change.

- `make -j1 test-all` passed 54 native Blood tests, 216 Python tests including 42 MCP cases, 19 Studio tests and 26 Node SDK tests. Both C linkage modes, native sessions, the 500-lookup WASM exchange, three 1,000-step differential runs (13, 42, 129) and indexed history (25,583 revisions, 5,935 live keys) passed. Blood lint reported zero findings. `make test-node-types` passed with TypeScript 6.0.3.
- The [merge gate tests](../tests/test_merge_gates.py) cover blocked publication with byte comparisons, corrected retries, selection, candidate edge deletions, date and numeric skew, atomic conflicts and overlap ordering. A separate local comparison matched 180 graph selections across 60 synthetic forks (seed 231). After rejected scoped merges with extra stdin, successful input-bearing writes on the same native handle reached the active branch and an independent CLI read returned the exact bytes.
- `make -j1 sanitize` passed 216 Python tests with each diagnostic CLI (ASan and UBSan). The native libraries and WASM were built separately without sanitizer instrumentation. All 54 Blood tests passed separately under `--asan`, `--ubsan` and `--release`.
- Offline Chrome passed [Studio checks](../tests/playground.mjs) at 1536×1024, 390×844 and 320×640, including the Merge Gates scenario and horizontal overflow checks. All three generated pages matched at 1,844,399 bytes each (SHA-256 `2a4bb94abf1ad05abe7927dbd0cba44e698104d26bfec8f9e8e319d0f0f4380a`).
- With both versions built on Blood 0.0.25, v0.7.0 (`809feab`) and this build passed [bidirectional exchange](../tests/cross_version.py), [77 byte-identical CLI replies and writes on masks 39, 47, 55 and 63](../tests/compat_v070.py), and [469 byte-identical native replies plus 216 filtered scenarios](../tests/compat_retrieval.py). The Format 2 source matched local main.

## v0.8.0-dev · Blood 0.0.25 · 2026-12-28

The upgrade in `89d239e` was tested on macOS 26.6.2 arm64 with Python 3.14.5 and Node 22.22.3. After `make bootstrap`, the verified compiler reported `blood 0.0.25 (store vintage #e480e909)`. The [release pins](../scripts/bootstrap.sh) include the installer, manifest, three Unix archives and the compiler extracted from each. Linux x86_64 and arm64 binaries were hashed only. Hosted CI for this pin is pending a PR, push to `main`, or manual dispatch.

- `make check` passed with zero lint findings. `make -j1 test-all` passed 52 native Blood tests, 204 Python tests, 18 Studio guide tests, 24 Node SDK tests, static and dynamic C clients, Python sessions and WASM interchange with 500 lookups. The three 1,000-step differential runs passed with seeds 13, 42 and 129. Indexed history passed at 25,583 revisions and 5,935 live keys.
- `make -j1 sanitize` passed all 204 Python tests with each diagnostic CLI (ASan and UBSan). Separately, `blood test --engine native` passed all 52 tests under each of `--asan`, `--ubsan` and `--release`. The C libraries and WASM module were built separately without sanitizer instrumentation.
- `make test-node-types` passed with TypeScript 6.0.3. After `make wasm`, the three Studio HTML files were byte-identical at 1,717,289 bytes each (SHA-256 `fc20e88c3160f75759396852ac03f53f70a32b1ab2d8535b1d250ce73e66f51b`). Studio tests ran in Node. Browser rendering was outside this run.
- A fresh build of v0.7.0 (`809feab`, Blood 0.0.23) exchanged format 2 files with v0.8.0-dev in both directions. [Cross-version tests](../tests/cross_version.py) passed dump, load, compaction and both readers. [CLI compatibility](../tests/compat_v070.py) matched 77 replies byte for byte and verified writes under masks 39, 47, 55 and 63. No new required features were added. [Native session comparisons](../tests/compat_retrieval.py) matched 469 replies byte for byte and verified 216 filtered scenarios with seed 800213.
- The [vector probe](../research/vector-probe/main.blood) passed 10,009 checks. The [replay meter](../benchmarks/measure.blood) built with the production modules and returned revisions `[1, 0]` for one present and one absent key. The earlier [A/B timings](../benchmarks/results/v080-dev.md) were collected with Blood 0.0.23.

## v0.8.0-dev · 2026-12-28

Local execution of `d50df7f` used Blood `0.0.23 (#d1b78d0b, store vintage #ce5d0f30)`, macOS 26.6.2 arm64 on Apple M4, Python 3.14.5 and Node 22.22.3. The comparison build was v0.7.0 `809feab` on the same host.

- `make -j1 test-all` passed with zero lint findings, 52 native Blood tests, 202 Python tests, 17 Studio guide tests and 24 Node SDK tests. The 40 MCP tests are included in the Python count and passed separately with CLI and native backends.
- Three golden scenarios (35 steps) passed once against the oracle and three times against the CLI. All three 1,000-step differential runs passed with seeds 13, 42 and 129.
- Static and dynamic C clients passed for one-shot and session calls. The session checks cover stale reads, file replacement, changes without a size increase, failed input followed by a successful write and short response buffers. The ctypes tests used eight independent files and 20 guarded rounds of eight writers. Indexed history passed at 25,583 revisions, 3,327 merged changes and 5,935 live keys. Compaction reduced the page count from 12,847 to 2,906.
- `make -j1 sanitize` passed all 202 Python tests against each diagnostic CLI, ASan and UBSan. Separately, `blood test --engine native` passed 52 tests under each of `--asan`, `--ubsan` and `--release`. The independently built C libraries and WASM module were outside this instrumentation.
- `make test-node-types` passed under TypeScript 6.0.3 in strict NodeNext mode with the ES2022 library. The WASM image interchange test included 500 lookups. The three generated Studio pages matched byte for byte (1,709,795 bytes each, SHA-256 `c59fbf82f2123322b3d0bc1a5da83221e09f35ba9e9a700d2b3ead34a96e930c`). WASM and simulated UI tests ran in Node. Browser rendering and other operating systems were outside this run.
- [CLI compatibility](../tests/compat_v070.py) checked 77 byte-identical replies and writes in both directions for format 2 masks 39, 47, 55 and 63. [Native compatibility](../tests/compat_retrieval.py) matched 469 replies byte for byte with seed 800213. For 216 filtered scenarios, rankings matched the v0.7.0 engine on eligible subsets. The explanation checks covered 2,376 hits and 10,299 term entries.
- [A/B measurements](../benchmarks/results/v080-dev.md) include all 45 direct controls, two graph workflow comparisons and an isolated SIMD check. All answer digests and five independent ranking digests matched. [Reproduction steps](../benchmarks/retrieval.md) describe the comparisons and their limits.

## v0.7.0 Core · 2026-12-27

Local execution on macOS 26.6.2 arm64 used the SHA-256-verified Blood `0.0.23 (#d1b78d0b, store vintage #ce5d0f30)`, Python 3.14.5 and Node 22.22.3. The base was `827c4d1`.

- `make test-all` passed 31 native Blood tests, 145 Python tests including 32 MCP tests, three 1,000-step differential runs (13, 42, 129), dynamic and static one-shot and session C clients, ctypes and session smoke tests, WASM interchange with 500 lookups, six playground guides and 22 Node SDK tests. Indexed history passed through 25,583 revisions with 3,327 merged changes and 5,935 live keys. Lint reported zero findings.
- `make sanitize` passed all 145 Python tests with each diagnostic CLI (ASan and UBSan). Separately, `blood test --engine native` passed 31 tests each with `--asan` and `--ubsan`. The independently built native library and WASM module were outside this instrumentation.
- `make test-node-types` passed under TypeScript 6.0.3 in strict NodeNext mode with the ES2022 library alone. The three generated playground pages matched byte-for-byte (1,410,818 bytes). WASM checks ran in Node. Browser rendering and other operating systems were outside this run.
- [Regression and review tests](../tests/test_analysis.py) cover historical cutoffs, packed vector input, both native Python clients, repeated regressions, stale guards, filtered conflict rollback, protected edge endpoints and malformed suites. [MCP tests](../tests/test_mcp.py) also passed separately over stdio with CLI and native backends.
- Additional synthetic session checks compared 100 search diffs (50 lexical, 50 hybrid, seed 709) to ordinary searches. Independently computed binary relevance metrics matched within `1e-14`. A second check (seed 710) verified transitions across 311 first-parent commits with 45 unrelated writes at seven step caps and checked 200 filtered previews on 120 keys.
- A CLI compiled from the v0.6.0 tag (`020815c`) using Blood 0.0.23 created a format 2 database with JSON, a vector, a directed edge, a snapshot and a divergent branch. Running `review`, `search-diff`, `bisect` and `eval` left the file byte-identical. After v0.7.0 applied a guarded selective merge, v0.6.0 read the merged value. Both CLIs verified revision 5, seven transactions, three pages and 28,022 bytes.

### Codex MCP preview

On 2026-12-28, [the optional Codex test](../mcp/README.md#test-codex-without-signing-in) passed against v0.7.0 (`809feab`). `make test-mcp-codex` built the native bindings and ran scripted tool calls through Codex CLI 0.180.0 and the BloodDB stdio server. The host was Arch Linux x86-64 (7.3.10-arch1-1) with Blood 0.0.23 (`304e45c1`), Clang 23.1.7, Python 3.14.10 and Bubblewrap 0.13.1.

The diff showed one change on `agent-1` (commit 4). The task owner changed from Sam to Alex and the status stayed `open`. Both `main` and snapshot `base` retained Sam at commit 1. The JSON field preview reported one change and no conflicts. The database bytes did not change. This check did not exercise model selection of tools, interactive approvals or merge application.

## v0.6.0 · 2026-12-24

Local integration on macOS 26.6.2 arm64 used Blood `0.0.22 (#609f4152, store vintage #97d9c993)`, Python 3.14.5 and Node 22.22.3. An earlier run on the same toolchain passed a clean bootstrap with an empty download cache. See [platforms](platforms.md) for all three archive checks.

- `make test-all` passed 28 native Blood tests, 112 Python tests, three 1,000-step differential runs (13, 42, 129), static and shared C clients, ctypes, WASM interchange, six playground guide tests, 16 Node SDK tests and indexed history through 25,583 revisions. Lint reported zero findings.
- [Search tests](../tests/test_search.py) compare BM25, cosine and RRF against a Python reference on synthetic inputs. They cover prefixes, diverged branches, snapshots, revision ceilings within a batch, mixed dimensions, missing channels, query permutations, ties and compaction. An additional local check compared 500 randomized queries with the independent reference (seed 599, 121 synthetic IDs). The Python oracle orders RRF sums with `Fraction`. For the tie at 5/198, native Blood, CLI, Python ABI and WASM all placed `a` at rank 19 ahead of `z` at rank 20.
- [Simulated zero links without file identity](../src/recovery_tests.blood) and real hard links both blocked writes and repair with `ERR_IO`. The source bytes stayed unchanged. Compaction from a hard-linked source produced a verified new file.
- All 25 MCP tests passed, including rejection of embedded NUL in search text on both CLI and native backends. Python discovery includes the nine search tests and 25 MCP tests. Strict TypeScript 6.0.3 checks passed.
- In an earlier compatibility check, a CLI built from `df9cc4b` with its pinned Blood 0.0.19 created a format 2 memory database with JSON, a vector, snapshot and branch. Hybrid search on the snapshot left the file byte-identical. After a development build of v0.6.0 edited the branch, v0.5.1 read that edit and both versions verified the file at revision 3.
- `make sanitize` passed 112 tests against each diagnostic CLI (ASan and UBSan). All 28 native Blood tests also passed separately under each sanitizer. The native library and WASM were built separately. This does not establish full instrumentation coverage.
- WASM checks ran in Node. The offline, documentation and Pages HTML files matched byte-for-byte (1,263,682 bytes each). Browser UI and Linux execution were outside this local run.

## Linux x86_64 · 2026-12-26

Local run on Ubuntu 24.04.5 LTS, kernel 6.12.120+, ext4, glibc 2.39, Intel Xeon (KVM, 4 CPUs). Post-`v0.6.0` `main` commit `c44d782f53868bfa3db31bf4446191879a6142e1`. Blood `0.0.22 (#22a8a91f, store vintage #97d9c993)`, Python 3.12.3, Node 22.24.0, Clang and LLD 20.1.2, `LLVM_PREFIX=/usr/lib/llvm-20`. The CLI reported `blooddb 0.6.0`. Hosted CI for this commit is recorded separately below.

- `make bootstrap` matched the pinned Linux x86_64 archive and compiler digests. `make demo-memory` completed.
- `make test-all` passed 30 native Blood tests, 124 Python tests, three 1,000-step differential runs (13, 42, 129), static and shared C clients, ctypes, WASM interchange, six playground guide tests, 20 Node SDK tests and indexed history through 25,583 revisions. Lint reported zero findings.
- `make test-mcp` passed 28 tests. Python discovery includes those MCP tests.
- `make sanitize LLVM_PREFIX=/usr/lib/llvm-20` passed 124 Python tests against the ASan CLI and 124 against the UBSan CLI. The diagnostic links emitted `ld.lld` ICF warnings and no sanitizer runtime errors. Native Blood tests were not re-run under the sanitizers in this local pass. The native library and WASM were built separately.
- Hosted [Linux x86_64](https://github.com/0xkernveil/BloodDB/actions/runs/51806643875/job/160161876795) and [Linux ARM64](https://github.com/0xkernveil/BloodDB/actions/runs/51806643875/job/160161876491) CI passed `make test-node-types` and `make test-all` on this commit. `make sanitize` was not yet enabled in hosted CI on that run. The macOS arm64 job in that workflow run was cancelled.
- Not tested in this local Linux run: macOS after later documentation edits, local Linux arm64, browser `make test-playground`, `make test-node-types`, and physical power-loss.

## v0.5.1 experimental · 2026-12-24

Local checks used macOS 26.6.2 arm64, Blood `0.0.19 (#54f5e63e, store vintage #c0ae8ad1)`, Python 3.14.5 and Node 22.22.3. The CLI reported `blooddb 0.5.1-experimental`.

- `make test-all` passed with zero lint findings, 22 native tests, 99 Python tests, three 1,000-step differential runs (13, 42, 129), static and shared C clients, ctypes, WASM interchange, six playground guide tests, 14 Node tests and indexed history through 25,583 revisions.
- [Simulated faults](../src/recovery_tests.blood) covered corrupt tails, a lost intermediate slot, a buffered root beyond EOF and path replacement or disappearance before locking. [CLI tests](../tests/test_v2.py) compared recovered bytes, backups and unchanged inputs. These tests do not establish physical power-loss safety.
- Separate MCP (21 tests), Node SDK (14 tests) and strict TypeScript 6.0.3 checks passed. `make wasm` regenerated identical 1,175,072-byte HTML files. No browser was started.
- `make sanitize` passed all 99 Python tests with each diagnostic CLI (ASan and UBSan). The native library was built separately. Blood 0.0.19 limits UBSan instrumentation to C and Objective-C sources.
- Linux package selection and environment exports were checked with simulated package availability. Hosted [Linux builds](platforms.md) for this patch are pending.

## v0.5.0 experimental · 2026-12-24

### Integrated release on macOS arm64

The integration run used synthetic data on macOS 26.6.2 arm64, APFS, with Blood `0.0.19 (#54f5e63e, store vintage #c0ae8ad1)`, Python 3.14.5 and Node 22.22.3. The CLI reported `blooddb 0.5.0-experimental`. See the [changelog](../CHANGELOG.md) for user-facing changes.

| Check | Observed result |
| --- | --- |
| `make test-all` | Blood check passed with zero lint findings. All 17 native and 96 Python tests passed. Three differential runs of 1,000 operations each passed with seeds 13, 42 and 129. Indexed history reached 25,583 revisions and 5,935 live keys. |
| Native bindings | C clients ran with static and shared libraries. Python ctypes passed with eight independent files and 20 rounds of eight competing writers. |
| `python3 -m unittest tests/test_mcp.py` | 21 passed, including both backends, lossless numbers, stale heads, rollback, lost responses after commit and negotiation away from MCP 2025-03-26. |
| `node --test tests/node_sdk.test.mjs` | 14 passed, including a source write between diff and preview on both CLI and WASM. |
| `make test-node-types` | TypeScript 6.0.3 passed strict NodeNext checks using only the ES2022 library. |
| WASM and playground | Native interchange, 500 lookups and six Node checks passed with the real WASM module and simulated controls. A separate `make wasm` regenerated identical `build/playground.html` and `site/index.html` files (1,168,404 bytes each). |

### Earlier v0.5.0 development checks

These checks predate the final merge. The counts describe the suites available at the time.

- Bootstrap and the full suite passed from a clean Git archive. The initial run covered 90 Python tests including 15 MCP tests, 12 Node SDK tests and TypeScript 5.9.3. Both ASan and UBSan CLI builds passed those 90 Python tests. The native MCP library was built separately. Blood 0.0.19 limits UBSan instrumentation to C and Objective-C sources.
- After review, all 21 MCP tests passed on Python 3.9.6 and 3.14.5. The [official TypeScript MCP clients](https://github.com/modelcontextprotocol/typescript-sdk) passed separate interoperability checks with `@modelcontextprotocol/sdk` 1.32.3 and `@modelcontextprotocol/client` 2.6.0 in default, automatic and pinned 2026-07-28 modes. Strict Ajv compiled all 19 input schemas. The four [documented launch commands](../mcp/README.md) completed a handshake and listed tools.
- Both Linux compiler archives matched the published sums. CLI, shared and static libraries and C clients cross-linked for x86-64 and arm64 ELF. Both workflow files passed `actionlint` 1.7.12. See the [platform matrix](platforms.md).

Hosted CI results for the integrated tree are pending. Browser checks of both themes and mobile layouts, tests inside OpenCode, Claude Code, Codex and Cursor, and Pages deployment remain open. The browser results below apply to earlier code. No physical power-loss test was performed.

### Linux x86-64 · 2026-12-24

[SemihMutlu07](https://github.com/SemihMutlu07) verified [PR #1](https://github.com/0xkernveil/BloodDB/pull/1) at `90af11b` on Arch / Omarchy Linux x86-64. These results cover the PR before the MCP, Node SDK and new playground changes.

Tested on an Intel Core i7-1165G7, 16 GB, btrfs, Omarchy (Arch Linux, kernel 7.3.10, glibc 2.44), with clang and LLD 23.1.5, Node 26.14.0, Python 3.14.10 and Google Chrome 159. The pinned compiler reports `blood 0.0.19 (#5e13f0cd, store vintage #c0ae8ad1)`. No product Blood source changed.

| Check | Observed result |
| --- | --- |
| `make bootstrap` | A copy of the tree without `build/` downloaded and installed the toolchain. All pinned digests matched and a modified archive was rejected. |
| `make test-all` | Check passed, zero lint findings, native tests 17/17, Python discovery 73/73, three differential seeds, C static and shared linking, Python ctypes, WebAssembly and indexed history passed. |
| `make demo` | Both walkthroughs finished. |
| `make sanitize` | All 73 Python tests passed on the ASan and UBSan builds with `LLVM_PREFIX=/usr`. |
| `make test-playground` | The offline Chrome suite passed with playwright-core 1.65.1. |
| Sync calls | An `LD_PRELOAD` shim saw one durable `put` take an exclusive non-blocking `flock` and call `fsync` twice. |

Not run on Linux: the benchmarks and research probes, which assume macOS tools, and any arm64 host. Physical power loss remains untested. All published performance numbers are from the Apple M4.

## v0.4.1 experimental · 2026-12-23 UTC

Tested locally on Apple M4, 16 GiB, APFS, macOS 26.6.2 arm64. The [pinned compiler](../research/blood-capabilities.md) reports `blood 0.0.19 (#54f5e63e, store vintage #c0ae8ad1)`. Product storage sources are at `193a539`. The [console and browser checks](../tests/playground.mjs) include the subsequent UI changes. Host checks are local and use synthetic data.

| Check | Observed result |
| --- | --- |
| `make test` | Blood check passed, zero lint findings. Native tests 17/17. Python discovery 73/73 across the oracle and compiled executable. Three golden scenarios and 3,000 differential operations with seeds 13, 42 and 129. |
| [Branch model](../tests/test_branches.py) and [DAG model](../tests/test_dag.py) | Three 250-step runs and an independent 285-operation, five-branch ancestry model. All branch pairs, merge bases, checkpoints, diff, source and destination guards and compacted views checked. |
| [Indexed history](../tests/indexed_history.py) | `make test-all` checks a shuffled 8,192-key tree with uneven key lengths, deletes and revivals. The main and worker views and pinned snapshot matched reference scans and all 11 scalar filters through merge, dump/load and compaction. Final history had 25,583 revisions. Separate runs of this script on ASan and UBSan builds produced the same totals. |
| [Merge cases](../tests/test_merge.py) | Eighteen randomized fork and merge cycles plus conflicting keys, nested values, lexeme preservation, criss-cross bases, rollback, compaction, anchors and pinned branches. |
| [Recovery](durability.md) | SimDisk publication at seven service boundaries × 16 seeds plus a successful run. Real child termination during import. Corrupted frames, pages, slots, histories and archives, exclusive backups, torn tail and successful repair tested separately. |
| [Compatibility](../tests/test_layout.py) | A fixed file header, 3,400 seeded edits and a snapshot reproduce the v0.4.0 digest. Dump/load and repair reproduce its bytes. Compaction emits the new layout. Boundary and interleaved-branch tests open full pending windows. |
| `make sanitize` | Both diagnostic targets passed all 73 Python tests. ASan used Homebrew LLVM 22. In Blood 0.0.19 UBSan covers C and Objective-C sources only. Neither run establishes absence of bugs. |
| `make test-bindings` | The C example linked and ran against both native libraries. The CLI independently verified both files. Python ctypes passed on eight independent files with four threads. Eight writers raced for one reviewed branch head for 20 rounds. Exactly one complete document, vector and edge group committed per round. |
| `make test-wasm` | Node checked six imports, native interchange in both directions, a 1,200-row batch, 500 lookups, memory queries and snapshots. |
| `make test-playground` | Chrome opened the offline file at three layout sizes. It exercised editing, a fork, snapshots, diff, unsaved edits, escaped data, vectors, edges, native file interchange, large i64 display, paged keys, BOM and CRLF, and rejected a corrupt file without losing the open view. |
| `make demo` | Both temporary walkthroughs finished. The memory example checks guarded merge, pre/post search and byte equality after dump/load. |

A clean Git archive at `a47bb79` built with the pinned compiler passed `make test-all demo` and the offline Chrome suite. The CLI, C header, archive, dylib, WebAssembly module and standalone HTML matched the development outputs byte for byte. `otool -L` listed only libSystem for the CLI.

The retained v0.4.0 executable verified a new append to an original format 2 file. Separate runs appended with v0.4.1 to a 600-edit file from v0.4.0 and to an earlier memory file, then verified both with the originating builds. Both old readers rejected the packed compaction outputs with `ERR_UNSUPPORTED_VERSION`. Format 1 golden files are also exercised by the [migration suite](../tests/test_v2.py).

The [measurements](../benchmarks/results/v041.md) include all three raw result files and unfavorable cases. They use the SHA-256 of the current native executable. See [how to reproduce](benchmark-methodology.md), [native embedding and browser prerequisites](embedding.md), and [limitations](roadmap-and-open-questions.md). The browser is volatile. Physical power loss, other operating systems and multi-writer throughput remain unverified. These results apply to the [public v0.4.1 experimental release](https://github.com/0xkernveil/BloodDB) on the tested host.

---

## Historical v0.1 verification record

Local run on 2026-12-23 (Moscow time), Apple M4, macOS 26.6.2 arm64, APFS. The production sources are at `ca4f9ce`, with additional tests at `60d4e7b` and an isolated build at `817e5d9`. Benchmark tooling is separate from the database. The native CLI was built with Blood 0.0.19 from the [pinned release](../research/blood-capabilities.md). The executable linked only to libSystem according to `otool -L`.

## Reproduce

```sh
make bootstrap    # fresh checkout
make probes
make test
make sanitize     # optional diagnostic builds, needs LLVM 22 for ASan
make demo
make benchmark    # archived comparison at 2c1ce2c, run on an idle Mac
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

All three recorded phases used the same executable (SHA-256 `8b4d202388ae4802ab646f0870b987a22628b4d4c568da23ea37b22318b8f43c`). The measured source hashes refer to the v0.1 checkout at `2c1ce2c`. Running the summary generator again reproduced both output files byte-for-byte. The native and Python measurements use synthetic seed-42 data. The normalized B2 projection, B3 lookup, B4 history and B4 as-of results also matched the corresponding stored digests in the [December 13 baseline](../benchmarks/results/standard_latest.json). The original CLI and the native SQLite comparator produced matching normalized full histories for both 100k streams.

An exploratory sync matrix overlapped with development work and a separate period of sustained disk activity. Its slowest observed durable 10k run exceeded 100 seconds. That entire pilot used an earlier executable. A subsequent run on the development store is preserved in commit `6949b0e`. The recorded series uses the same final executable for all phases, with tests completed before timing and no individual outliers removed.

## Remaining limits

- Physical loss of power, a failing SSD, uncooperative writers and other operating systems have not been tested.
- The Apple Clang 17 AddressSanitizer runtime stalled during initialization before main. `make sanitize` scopes Homebrew LLVM 22 to the ASan build. The ordinary executable still uses the default compiler.
- Checksums cannot detect exact truncation at a valid record boundary. A failed write or a lost acknowledgement requires checking the reopened file before retrying.
- The [G3 measurements](../benchmarks/results/native_summary.md) include startup, full replay, and the per-record sync cost. The next index design must keep an explicit full verification path.
- The historical v0.1 build included no data migration from future formats, transaction protocol, snapshots, branches or production durability guarantee.
