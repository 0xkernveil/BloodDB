# Reproducing retrieval measurements

Use two trusted builds on the same host, with the same compiler, filesystem and Python environment. Run the jobs sequentially. `make benchmark-retrieval` builds the CLI and native library, then runs the default suite. The manual steps below include additional controls. The memory and multi-head CLI controls require Apple Silicon and macOS resource accounting.

See [v0.9.0 measurements](../docs/validation.md#retrieval-on-apple-m4) for first-query cost and warm session comparisons, including incoming graph traversal.

The [v0.8.0-dev record](results/v080-dev.md) includes timings and SHA-256 comparisons against `809feab` on Apple M4.

## Scoped support lookup

After `make bootstrap`, run `make bindings` and `PYTHONPATH=bindings/python python3 benchmarks/retrieval.py` from the repository root with assertions enabled. The [driver](retrieval.py) runs 16 queries against 128 synthetic documents in one buffered native session. A `live=1` predicate selects 96 documents. The other 32 deliberately match both the words and the vectors. An unfiltered control checks that these distractors can enter the top three.

Each of eight word pairs shares a one-hot vector. Only the first word occurs in the matching live document. Other live documents have unrelated text and perturbed vectors. The driver checks the ordered IDs against the expected lexical matches and cosine rankings. For this fixture, a lexical match already ranks first by vector, so fusion preserves the vector order. An alias has no live lexical hit. These checks measure filter behavior, not real-world relevance or fusion when the channels disagree.

Each JSON line reports the top hits, normalized hash and ten warm batches after an untimed check. Throughput includes Python query construction, native search and decoding the returned IDs. It excludes setup and validation. Compare only runs on the same host and build settings.

## Capture a baseline

Build the earlier revision with `make -j1 build bindings`. Use a new directory under `build/` for each revision. The following example retains the Apple Silicon artifacts needed to exercise a previous build after switching revisions. Use `libblooddb.so` on Linux for the native-only suite.

```sh
mkdir build/before
cp build/blooddb build/libblooddb.dylib bindings/python/blooddb.py \
   mcp/blooddb_mcp.py mcp/blooddb_tools.py build/before/
python3 benchmarks/run_memory.py --compiler ./build/toolchain/bin/blood --out build/before/memory.json
python3 benchmarks/run_session.py --out build/before/session.json
python3 benchmarks/run_get_many.py --compiler ./build/toolchain/bin/blood --out build/before/get-many.json
```

Use the **same** retrieval runner for both sides. If the baseline predates the runner, invoke it from the newer checkout with the saved artifacts. This loads code from the artifact directory. Keep it private and use only trusted SDK and server files. The JSON `checkout` field identifies the runner's checkout. The binary and module hashes identify what actually ran.

```sh
python3 benchmarks/run_retrieval.py --artifacts build/before --controls build/before --out build/before.json
python3 benchmarks/run_retrieval.py --artifacts build/before --supplement --out build/before-extra.json
```

## Measure a candidate

Rebuild, then repeat the three control commands using `build/after/`. A newer session runner can also verify every mixed round against the saved library and wrapper via `--artifacts build/before`.

```sh
python3 benchmarks/run_retrieval.py --controls build/after --compare build/before.json --out build/after.json
python3 benchmarks/run_retrieval.py --supplement --compare build/before-extra.json --out build/after-extra.json
python3 tests/compat_v070.py --previous build/before/blooddb
python3 tests/compat_retrieval.py --previous build/before/libblooddb.dylib
```

The last two commands expect v0.7.0 artifacts. Use `libblooddb.so` for the session check on Linux. The CLI test exchanges writes on four format 2 layouts. The [native comparison](../tests/compat_retrieval.py) uses the current Python session adapter for both engines and compares raw replies. It also checks filtered rankings against a v0.7.0 database populated with only the eligible documents and their vectors. The latter comparison excludes revision numbers because the subset has a different write history. On other supported native hosts, omit `--controls` on both sides to run just the portable native workload. For targeted runs use `--only lexical hybrid eval_32` and compare against a baseline containing those metrics.

## Small Apple Silicon controls

Use the history runner to measure a point lookup on the oldest row of a full 512-edit tail. It checks every answer byte for byte, verifies the database and saves the input and answer digests. The isolated SIMD probe compiles the current checkout’s kernel. Record it on each revision before switching sources, or use the same runner with the corresponding kernel source in place.

```sh
python3 benchmarks/run_history.py --compiler ./build/toolchain/bin/blood --overlay-only build/before/blooddb --out build/before/overlay.json
python3 benchmarks/run_history.py --compiler ./build/toolchain/bin/blood --overlay-only build/blooddb --out build/after/overlay.json
python3 benchmarks/run_v4.py --compiler ./build/toolchain/bin/blood --probe-only --out build/after/probe.json
```

For the history comparison, require equal `full_overlay.input_sha256`, `status` and `get.sha256` on both sides. For the probe, compare all 31 checksums and the reported SHA-256. A changed cosine kernel source hash is expected.

## What the timer includes

- Default retrieval uses 2,048 documents and 2,048 shuffled 128-dimensional embeddings with 64 edits on a separate branch. The mixed 32-query suite has four hybrid queries sharing an embedding. The distinct suite uses 32 different embeddings. The supplement includes dense lexical and hybrid suites, hybrid bisect, contiguous and shuffled key lists, 64 histories and four MCP searches. It also reruns the distinct suite after replacing the embeddings of the 64 edited documents. This forces a fresh vector ranking on the second view. Each suite is checked against 64 separate searches and independently computed Recall, MRR and NDCG.
- The mixed-dimension control replaces 32 main-branch embeddings with three-component vectors in reverse ID order. It checks all 2,016 dimension skips and the UTF-8 tie order at the top-ten cutoff. Use `--only vector_mixed_dimensions` for this control alone.
- `--only bisect_pending_192` measures a different history shape. It alternates 16 keys through 192 short edits without a checkpoint, checks all eleven transitions and verifies the last failing revision. The `session_snapshot_64` control then pins that history, advances the active branch and reads the 16 keys four times through the snapshot. It checks every document against the generated input and checks the active value afterwards. Setup and verification are outside the timer.
- Each retrieval or grouped history metric uses one warmup, then nine samples by default. The native session includes the Python call and response decoding where requested. MCP uses real in-process server dispatch and encoding, excluding stdio and model latency. The server's request budget caps the number of MCP samples. History creates 4,096 buffered edits in four atomic groups. Verification and full export parity checks for each write or compact sample run outside its timer.
- Imported controls retain their own settings. The CLI controls include process startup. The 10k-vector control verifies three exhaustive Python rankings. The multi-head runner normalizes the one-key envelope against independently checked branch heads. The session runner times groups of 64 operations, uses buffered writes and checks the answers of every round. The legacy mixed digest represents the final round. The newer runner also saves the digest of all mixed rounds.
- Compare medians on the same corpus and inspect the raw samples and p95. Startup, cache warmth, power management and host load can dominate small deltas. A buffered-write result says nothing about durable sync latency. The synthetic review and merge cases represent sparse edits with unchanged embeddings.

## Comparing a pinned graph workflow

The graph case uses one snapshot of 1,024 JSON documents and 24 links. A later write changes the live head. The composed client already knows the snapshot revision and makes 41 calls through one warm Python session. It runs one BM25 search, lists links for eight seeds and fetches 32 documents. It uses the same fixed one-hop, outgoing relation and assembles the response in Python. The engine command resolves the same data in one shared lock. Both paths check the SHA-256 of the entire answer, including all scores, document revisions, edge properties and ordering.

```sh
python3 benchmarks/run_retrieval.py --artifacts build/before --context composed --rounds 21 --out build/graph-before.json
python3 benchmarks/run_retrieval.py --context composed --rounds 21 --compare build/graph-before.json --out build/graph-composed.json
python3 benchmarks/run_retrieval.py --context native --rounds 21 --compare build/graph-before.json --out build/graph-native.json
```

The earlier release has no native context command. Report the client and single-command results separately. The composed baseline requires a stable snapshot and excludes concurrent writers, network requests and model latency.
