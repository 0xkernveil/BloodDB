# BloodDB v0.8.0-dev measurements on Apple M4

Local synthetic A/B on 2026-12-28 (Moscow). The baseline is v0.7.0 `809feab`. The candidate is `d50df7f`. Both used Blood 0.0.23 `#d1b78d0b` on the same 16 GiB Apple M4 running macOS 26.6.2 arm64 and Python 3.14.5. No format feature bits changed.

[Raw samples, build fingerprints and full SHA-256 values](v080-dev.json) · [Reproduction and workload definitions](../retrieval.md)

## Where latency changed

Of the 45 direct comparisons, 37 had lower median latency. The other eight were fresh CLI calls in the multi-head benchmark, up 0.91–4.84%. The largest such difference for a single invocation was 0.086 ms. A single explicit 100-head command improved from 2.1655 to 1.9902 ms. The exact vector CLI’s sampled peak resident set rose from 3,504 to 3,600 KiB. Native suite memory was outside the resource sampler.

The largest speedup, 46.643× on `eval_32`, uses 28 lexical and four hybrid queries sharing an embedding. The distinct suite uses 32 different embeddings. It measured 26.522× with unchanged vector links and 16.970× when the second view also replaced 64 embeddings. Timings use the same selected views and relevance sets in both builds.

## Reading the results

The first two timing columns are medians in milliseconds. Ratio is v0.7.0 median divided by candidate median. Below 1.0 means slower. Both p95 columns are in milliseconds. The final column shows the common 12-digit prefix after checking the complete digest. The first 45 rows compare the same operations. The two graph workflow rows and the isolated kernel have separate interpretations below.

- Native retrieval used 2,048 documents and 2,048 shuffled 128-dimensional embeddings with 64 document edits. The five 32-query suites were checked against 320 individual searches in each version. Their independent ranking digests and Recall, MRR and NDCG checks passed. The dense and refreshed controls distinguish reuse of unchanged embeddings from recomputation.
- Native retrieval and grouped history each use one warmup followed by nine timed samples. The grouped history uses four buffered batches of 1,024 edits. Session read and mixed controls use 21 rounds. Each mixed round has 64 reads and 16 buffered writes. The mixed table digest covers the final round. The complete 21-round transcript was also checked with both libraries.
- CLI timings include process startup with warm filesystem caches. The 10,000 × 768 vector case has 31 samples. Three exhaustive Python f64 reference rankings agreed on every top-ten ID, with maximum score error `2.38884918e-08`. Multi-head cases use 33 samples and validate a normalized answer per branch count. A loop launches one process per branch. Explicit and prefix selection each use one process. Differences of a few percent can reflect launch and host variation.
- MCP timing includes native tool dispatch and response encoding. It excludes transport and model time. The pending-history control checks 192 commits and eleven transitions. The CLI history control reads the oldest item in a 512-edit tail with 495,506 pending bytes, checking all 31 replies byte for byte. Snapshot reads perform 64 lookups after a later active edit.
- The graph baseline assembles one response through 41 calls on a pinned snapshot. `context_composed` repeats that client workflow on the candidate. `context_native` uses the new single-command path. All three returned the same eight seeds, 32 nodes and 24 edges, including revisions and scores, over 21 measured samples each. v0.7.0 had no native context command.
- The last row measures the isolated cosine kernel. All 31 checksum samples agreed, with 10,009 checks and maximum absolute error `2.66677399e-08` against Python f64. These timings exclude the database, command parsing and I/O.

## All measurements

| Workload | v0.7.0 ms | v0.8 dev ms | Ratio | Before p95 | After p95 | SHA-256 |
|---|---:|---:|---:|---:|---:|---|
| `lexical` | 1.9833 | 1.6162 | 1.227× | 2.0935 | 1.6583 | `b13d0d14baf2` |
| `lexical_unicode` | 1.9364 | 1.4377 | 1.347× | 1.9560 | 1.4600 | `198f53bf20f9` |
| `hybrid` | 2.7702 | 2.1012 | 1.318× | 2.8531 | 2.1772 | `ca0beef4839b` |
| `vector` | 0.5358 | 0.4618 | 1.160× | 0.5635 | 0.4672 | `a45831072500` |
| `eval_32` | 133.0657 | 2.8528 | 46.643× | 140.6022 | 2.8947 | `6f541b73f149` |
| `eval_distinct_32` | 181.3998 | 6.8395 | 26.522× | 186.4706 | 7.0571 | `50b74bc447b6` |
| `search_diff` | 4.0587 | 1.7127 | 2.370× | 4.1277 | 1.7548 | `4ab83c798bba` |
| `search_diff_same` | 4.0894 | 1.6105 | 2.539× | 4.2298 | 1.6164 | `9f47d9f08115` |
| `bisect` | 12.3963 | 2.0023 | 6.191× | 12.5004 | 2.0119 | `048a160e264b` |
| `diff` | 0.4044 | 0.1227 | 3.297× | 0.4181 | 0.1286 | `3c96d7ce7999` |
| `review` | 2.2436 | 0.1275 | 17.597× | 2.2670 | 0.1385 | `efbe4ec05f95` |
| `merge_preview` | 0.9214 | 0.1017 | 9.063× | 0.9435 | 0.1093 | `757ed6d7806f` |
| `session_get_64` | 1.9791 | 1.4841 | 1.334× | 2.0045 | 1.5729 | `2795bac8d8af` |
| `session_get_many` | 0.9559 | 0.4386 | 2.179× | 0.9823 | 0.4546 | `cca04805fc39` |
| `session_prefix` | 0.0556 | 0.0518 | 1.074× | 0.0766 | 0.0634 | `b13a85e7fc16` |
| `mcp_get_8` | 0.6105 | 0.4352 | 1.403× | 0.6743 | 0.4523 | `20c9130b7970` |
| `history_batch` | 15.7169 | 2.3584 | 6.664× | 15.7572 | 2.4015 | `55d21f9c3ea4` |
| `history_verify` | 15.1062 | 1.6409 | 9.206× | 15.2589 | 1.6508 | `a8ef54286103` |
| `history_compact` | 17.4875 | 3.7245 | 4.695× | 17.7159 | 3.7524 | `4d67134d6bf5` |
| `cli_vector_10k` | 13.3002 | 11.3378 | 1.173× | 13.6615 | 11.6244 | `f8e40af440f4` |
| `cli_loop_1` | 1.7825 | 1.8438 | 0.967× | 2.0068 | 1.9925 | `9d78a119931b` |
| `cli_explicit_1` | 1.7693 | 1.8536 | 0.955× | 1.9400 | 1.9918 | `9d78a119931b` |
| `cli_prefix_1` | 1.7847 | 1.8711 | 0.954× | 2.0075 | 1.9598 | `9d78a119931b` |
| `cli_loop_10` | 17.8838 | 18.5821 | 0.962× | 19.2668 | 18.8912 | `8392036e285e` |
| `cli_explicit_10` | 1.8283 | 1.8695 | 0.978× | 1.9487 | 1.9796 | `8392036e285e` |
| `cli_prefix_10` | 1.8009 | 1.8687 | 0.964× | 1.9238 | 1.9716 | `8392036e285e` |
| `cli_loop_100` | 179.4808 | 185.5553 | 0.967× | 182.8028 | 186.4917 | `c9a720f40521` |
| `cli_explicit_100` | 2.1655 | 1.9902 | 1.088× | 2.2845 | 2.1112 | `c9a720f40521` |
| `cli_prefix_100` | 1.9601 | 1.9779 | 0.991× | 2.0815 | 2.0507 | `c9a720f40521` |
| `one_shot_reads` | 3.2311 | 2.4665 | 1.310× | 4.9402 | 2.4818 | `4add66477718` |
| `session_reads` | 1.8626 | 1.4985 | 1.243× | 1.9545 | 1.5284 | `4add66477718` |
| `one_shot_mixed` | 7.8074 | 6.7547 | 1.156× | 11.2025 | 9.3299 | `29398b2c75bc` |
| `session_mixed` | 2.2923 | 2.0052 | 1.143× | 2.3398 | 2.0495 | `29398b2c75bc` |
| `eval_dense_32` | 210.5436 | 9.6443 | 21.831× | 213.2800 | 9.8045 | `b23f8cf76786` |
| `eval_dense_lexical_32` | 162.9638 | 6.2337 | 26.142× | 164.1445 | 6.2499 | `1e86eb483a13` |
| `hybrid_bisect` | 16.6404 | 3.3496 | 4.968× | 16.7547 | 3.4507 | `ba08048b530c` |
| `session_get_many_dense` | 0.5867 | 0.3136 | 1.871× | 0.5925 | 0.3250 | `9ed75ed2e4f1` |
| `session_get_many_random` | 1.5725 | 0.4004 | 3.928× | 1.6074 | 0.4287 | `b45e7d8a7041` |
| `session_history_64` | 2.0024 | 1.6725 | 1.197× | 2.0385 | 1.8936 | `792d5cb487d8` |
| `mcp_hybrid_4` | 12.5066 | 9.1760 | 1.363× | 12.6256 | 9.3567 | `4ad56de279a3` |
| `eval_refreshed_32` | 185.1245 | 10.9091 | 16.970× | 191.1365 | 11.1691 | `00e3da69ddcb` |
| `vector_mixed_dimensions` | 0.5125 | 0.4161 | 1.232× | 0.5635 | 0.4576 | `fea333238b36` |
| `bisect_pending_192` | 6.1996 | 0.4818 | 12.869× | 6.5314 | 0.5003 | `fe899dd41929` |
| `session_snapshot_64` | 8.8352 | 1.1915 | 7.415× | 8.9710 | 1.2179 | `524dcb7d4f0b` |
| `cli_pending_512` | 2.2095 | 2.1907 | 1.009× | 2.3916 | 2.2700 | `fd20379cc90b` |
| `context_composed` | 1.6264 | 1.1926 | 1.364× | 3.9021 | 1.2491 | `ced0521f8781` |
| `context_native` | 1.6264 | 0.2305 | 7.055× | 3.9021 | 0.2398 | `ced0521f8781` |
| `cosine_kernel` | 1.4203 | 1.0904 | 1.302× | 1.9225 | 1.3590 | `4cb6ef3bbc1d` |

## Limits

These are local observations from one machine. Timing ratios are workload specific. A single run does not establish a statistically significant difference for small effects. Buffered write results exclude stable sync costs. Search still scans selected rows. Full hybrid rankings, dense queries and reverse graph traversal can need substantial memory. No Linux, browser rendering, physical power failure or production workload was tested for this record.
