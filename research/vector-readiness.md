# Local memory admission criteria

Decision scope is a **private, opt-in** vector and directed-edge module on the existing engine. The architecture decision is [ADR-006](../docs/decisions/ADR-006-embedded-versioned-evolution-path-c.md). These test budgets were chosen here for the development Mac before implementing the module. They are engineering targets for a small local collection. They do not establish an SLA or performance on another machine.

| Check | Requirement |
| --- | --- |
| C14 | A Blood routine using std.simd.f32x4 with actual four-lane FP multiply and add instructions in the arm64 binary. No external math kernel or unsafe code. |
| Numeric accuracy | Finite cosine for nonzero finite data, maximum absolute error ≤ 0.00001 against f64 on 10,000 synthetic 768-dimensional vectors. Extra cases for nonmultiples of four, unaligned data and extreme magnitudes. |
| Kernel budget | 31 timed full scans of 10,000 × 768 f32, warm p95 ≤ 20 ms, total process peak RSS ≤ 64 MiB. |
| Storage budget | Warm standalone format 2 get on 100k keys and on the 1,000 MiB logical corpus under 25 ms p95 with ≤ 16 MiB peak RSS. Verify both corpora and compare the stored documents to the input. |
| Branch safety | Successful differential histories and independent branch/merge models, criss-cross bases, guarded heads, conflict rollback, atomic fault injection, compaction, native and WebAssembly interchange. |
| End-to-end acceptance after admission | 10,000 × 768 f32 on a real branchable file, exact scan plus top 10 results, warm standalone p95 ≤ 100 ms and peak RSS ≤ 96 MiB. Compare order and scores to an independent f64 implementation. Check snapshots, branches, merges, compaction and transfer. |

Warm measurements include only the described operations. A separate process is used for every CLI sample. File cache is not evicted. Report unfavorable results too. If a budget fails, investigate before enabling the feature. Keep the module local, synthetic and experimental. No remote model, vector service, approximate index or autonomous agent is involved.

## Admission decision, 2026-12-23 UTC

**GO WITH LIMITATIONS** for implementation of the opt-in module on this Mac. The native kernel and the existing branchable storage path passed their budgets. The combined workload passed its separate check below. No implication for public release, large collections, other CPUs or a browser latency budget.

Measured on an Apple M4 with 16 GiB on macOS 26.6.2 arm64 and the [pinned compiler](blood-capabilities.md). The [first run](../benchmarks/results/v040-admission.json) used v0.4.0 at `54ebbd0` and the preserved v0.1.0 at `2c1ce2c`. The [repeat](../benchmarks/results/v040-bounded.json) used the same format after reusing staging capacity on import and pre-sizing the buffer on replay. The SHA-256 of each tested binary is in the corresponding file.

- C14 passed. The [Blood driver](vector-probe/main.blood) times each full scan inside the process. `otool -tvV` showed three `fmul.4s` and three `fadd.4s` in the inner loop. An unaligned matrix with mixed signs, odd lengths, the smallest positive subnormal and largest finite f32 gave 10,009 checks, maximum absolute error 2.67 × 10⁻⁸, first-run p50/p95 1.38/1.77 ms, peak 30.83 MiB. The comparison uses a scalar f64 path. The probe times a sum of cosines, without file access or result ranking.
- A [five-branch reference model](../tests/test_dag.py) computed complete ancestor sets for 285 interleaved operations. It checked the set of maximal bases, conflicting keys, merge outcomes, every reachable parent list, all branch pairs, repeated verification and compacted views. Other checks included 3 × 250 scoped operations, 18 randomized fork and merge cycles, atomic publication faults, typed data, snapshots and dual-parent histories.
- An additional regression budget of 96 MiB for bulk import and verification was added after the initial experiment exposed excess RSS. With default runtime settings the 1,000 MiB import peaked at 525.66 MiB and verification at 542.70 MiB. Running that verification with `BLOOD_RT_NOCACHE=1` gave 37,208,064 bytes. The buffer changes bring the defaults within budget. No runtime environment override is required. This measures process residency, not a proof of leak freedom.

### Storage measurements after buffer reuse

| Workload | Import ms | Import peak MiB | Verify ms | Verify peak MiB | Get p50 / p95 ms | Get peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 100k, buffered | 272.59 | 14.03 | 275.15 | 45.41 | 1.71 / 1.85 | 2.00 |
| 100k, Stable | 461.48 | 14.02 | 279.85 | 45.42 | 1.75 / 1.92 | 2.00 |
| 1,000 MiB, buffered | 1,819.68 | 11.75 | 1,638.69 | 27.97 | 1.79 / 2.28 | 2.02 |

A snapshot of each initialized corpus added 4,548 bytes. The larger corpus has 256,000 documents occupying 1,000 MiB of legacy frames, plus a 64-byte legacy header. Its v2 file occupied 1,007.15 MiB. The 100k file grew from 44.09 to 46.70 MiB. The legacy buffered writer was faster on both inputs in these runs (252.97 ms and 1,666.58 ms). Its standalone get medians were 70.04 ms and 322.23 ms. Format 2 adds index and publication work and pays the full replay cost at verify time. Both versions returned the same documents, revision numbers and export hashes.

Reproduce with `make benchmark`. [The runner](../benchmarks/run_v4.py) writes fresh observations to `build/v4-measurements.json`. Pass `--legacy PATH` to include a verified older binary. The standard profile uses seed 42. Every document, ID, operation, revision and original JSON spelling is compared after import. There are three timed 100k imports after a warmup, one large import per configuration, one verification, and 31 timed warm standalone gets (five for the older comparison). Times for import and verify include BSD time and process launch. Get timing uses direct process launch with a separate RSS sample. Percentiles use nearest rank. Caches are warm and disk sync policy applies to writes. Results are local, single-process observations. No general engine comparison is implied.

## End-to-end acceptance

**PASS on native Apple Silicon.** [The driver](../benchmarks/run_memory.py) generated 10,000 synthetic 768-component f32 vectors in shuffled physical order. It checked the top ten against independent Python f64 dot products and norms for three different queries. It also checked a branch-only deletion, retained snapshot, three-key diff and merge, a directional edge, compaction, dump and reload. The [initial end-to-end run](../benchmarks/results/memory-initial.json) measured 13.89 ms p50, 14.25 ms p95 over 31 warm CLI processes, with 3.09 MiB peak RSS for the search. These numbers include process start, file open, reading the stored query, row checks, exhaustive scoring, ranking and result output. No external model or embedding time is included. Reproduce using `make benchmark-memory`.

## Final format 2 repeat

The [v0.4.1 report](../benchmarks/results/v041.md) repeats the storage, history and exact vector checks after the packed page change. It also measures 100,000 repeated updates with several commit sizes and the worst-count pending overlay. The initial runs above explain the decision at the time. Use the repeat for the current executable.
