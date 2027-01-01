<p align="center">
  <img src="docs/assets/blooddb-hero.jpg" alt="BloodDB — Git for Local Data & Agent Memory, built in Blood" width="100%" />
</p>

<p align="center">
  <strong>SQLite's simplicity. Git's safety. Built for AI agents that touch real local state.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-dc1d34?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/version-v0.10.0--dev%20experimental-18181b?style=flat-square" alt="v0.10.0-dev experimental" />
  <img src="https://img.shields.io/badge/written%20in-Blood%200.0.28-dc1d34?style=flat-square" alt="Written in Blood 0.0.28" />
  <img src="https://img.shields.io/badge/runtime-CLI%20%7C%20C%20%7C%20Python%20%7C%20WASM%20%7C%20Node%20%7C%20MCP-18181b?style=flat-square" alt="CLI C Python WASM Node MCP" />
</p>

---

**BloodDB** is an embedded, single-file, versioned database written from scratch in [**Blood**](https://github.com/anomalyco/blood).

Every edit is versioned automatically. You can pin a **4.5 KiB snapshot** of a 1 GiB database, fork an isolated **writable branch** for an AI agent, inspect a field-level **diff**, run a guarded **3-way merge**, and query **exact SIMD vector embeddings and knowledge-graph edges** across any branch or point in history — all inside one `.bdb` file with zero servers, zero daemons, and zero hidden engines.

> [!NOTE]
> **Independent project:** BloodDB is an independent open-source project built in Blood (`0.0.28`, pre-alpha) and is not officially affiliated with Anomaly or the Blood language team. See the [platform matrix](docs/platforms.md) for tested builds.

## Try BloodDB v0.10.0-dev

Run the [native MCP server](mcp/README.md) directly from a single binary. Read a branch incrementally with [changes](docs/branches.md#change-feed), or transfer a proposed edit between files with [bundle](docs/branches.md#branch-delta-bundles). The development build keeps Blood 0.0.28, the v0.9.0 C ABI and Format 2.

```sh
./build/blooddb mcp notes.bdb --read-only
# In another terminal, with an existing main branch and a draft branch
./build/blooddb changes notes.bdb --branch main --since 0 --limit 20
./build/blooddb bundle create notes.bdb draft --base main --output draft.delta
./build/blooddb bundle inspect draft.delta
./build/blooddb bundle apply peer.bdb draft.delta --create-branch proposal --dry-run
```

Native sessions reuse [lexical postings and reverse edges](docs/query-engine.md#native-session-indexes). Run [retrieval checks on a proposed merge](docs/branches.md#retrieval-gates) or stream [a snapshot to Parquet](docs/parquet.md). Existing Format 2 files need no migration.

See [Format 2](docs/format-v2.md) for the on-disk contract.

- **[Debug a ranking](docs/query-engine.md#explaining-a-ranking).** Narrow a query to live JSON documents with `--where`. Add `--explain` to see term frequencies, cosine similarity and each contribution to the fused rank.
- **[Retrieve graph context](docs/memory.md#graph-context-in-one-call).** Return ranked seeds, neighboring documents and edges from one version in one read. Use [`blame`](docs/branches.md#field-provenance) to trace a field to the commit that last changed it.
- **[Open BloodDB Studio](https://0xkernveil.github.io/BloodDB/)** or [build a single offline HTML file](docs/embedding.md#offline-playground). Drop a format 2 `.bdb` into the tab, scrub its timeline and inspect directed links in Knowledge Graph. The WASM engine works on a local copy. Download the file to keep edits.
- **Try [Merge Gates](docs/branches.md#merge-gates) in BloodDB Studio.** Two valid edits put a hotel checkout before arrival. Inspect the failed date rule, two conflicting customer tiers and a warning about similar pricing notes.
- **Try RAG Regression & Memory Review.** In Search Lab, bisect the loss of `deployment-guide` from the top three. In Memory Review, check the stale embedding and merge only the release notes.
- **[Connect an agent over MCP](mcp/README.md).** Copy the local stdio configuration for OpenCode, Claude Code, Codex or Cursor. Start with one private database and ask your agent to preview a merge.
- **[Use Node.js or TypeScript](bindings/node/README.md).** Import the local ES module and choose a file-backed CLI or a WASM volume. No npm dependencies.

See the [changelog](CHANGELOG.md) for new features and the [verification record](docs/validation.md) for results by platform.

---

## Why BloodDB?

Modern local apps and AI agents share the same failure mode: **one bad write silently overwrites good state.**

[LanceDB supports writable table branches](https://docs.lancedb.com/oss/v0-42-0/tables/branching), including isolated backfills and index experiments. BloodDB keeps documents, embeddings, directed edges and their histories together in one embedded `.bdb` file. It runs without a daemon and supports native three-way merging of top-level JSON fields.

Use [`review`](docs/branches.md#review-and-selective-merge) to flag protected changes and stale embeddings. Use [`search-diff`, `bisect` and `eval`](docs/query-engine.md#retrieval-regression) to trace a lost hit and measure retrieval quality before merging. The same engine runs without a server in WebAssembly. Explore these commands in [BloodDB Studio](https://0xkernveil.github.io/BloodDB/).

- **Fork before you trust:** Give every AI agent or risky job its own branch (`branch create agent-1`). If it hallucinates 50 bad edits, drop the branch — `main` never flinched.
- **Review & merge safely:** Inspect changes (`diff --values`), preview conflicts (`merge --dry-run`), merge non-overlapping JSON fields (`--json-fields`), and enforce optimistic concurrency (`--if-head` / `--if-source`).
- **Time-travel everything:** Restore any key to any prior revision without destroying history, or pin instant O(1) snapshots (`4.5 KiB` overhead on a `1 GiB` file).
- **Documents + Vectors + Graph in one atomic commit:** Store JSON, UTF-8 text, raw bytes, `f32` embeddings, and directed edges together in `batch --atomic` — and run exact cosine search on `main`, a draft branch, or a historical snapshot.
- **Agent integrations** include a [drop-in skill](skills/blooddb/SKILL.md), scoped MCP tools, a structured CLI, native C and Python bindings, a Node SDK and BloodDB Studio for offline WebAssembly.

<p align="center">
  <img src="docs/assets/blooddb-workflow.jpg" alt="BloodDB branching, diff, merge and verify workflow" width="100%" />
</p>

---

## Verified Performance (Apple M4)

On the [v0.9.0 Apple M4 workload](docs/validation.md#retrieval-on-apple-m4), warm lexical search fell from 1.704 to 0.223 ms and hybrid search from 3.566 to 1.450 ms. Building the index increased the first lexical call in a fresh session from 3.739 to 5.062 ms.

The [v0.8.0-dev measurements](benchmarks/results/v080-dev.md) compare `d50df7f` with v0.7.0 on one 16 GiB Apple M4. With 2,048 documents and 2,048 embeddings, median time for a two-view `eval` with 32 distinct hybrid queries fell from 181.40 to 6.84 ms. When the second view also replaced 64 embeddings, median time fell from 185.12 to 10.91 ms. The 10,000 × 768 CLI vector search went from 13.30 to 11.34 ms. All five ranking digests matched.

Eight of the 45 direct comparisons took 0.91–4.84% longer. All eight include fresh CLI launches for multi-head reads. The [raw samples](benchmarks/results/v080-dev.json) include every measured case. See [reproduction steps](benchmarks/retrieval.md) for corpus, timing and parity checks.

### Historical v0.4.1 results

The table below uses the [v0.4.1 storage and memory runs](benchmarks/results/v041.md) and [native comparisons](benchmarks/results/native_summary.md).

<p align="center">
  <img src="docs/assets/blooddb-benchmarks.jpg" alt="BloodDB v0.4.1 Apple M4 benchmark highlights" width="100%" />
</p>

| Metric | BloodDB v0.4.1 | Context & Comparison |
| :--- | :---: | :--- |
| **Point `get` on 1 GiB DB** *(fresh CLI process)* | **2.01 ms** p95 (`2.11 MiB` RAM) | Down **160×** from v0.1 (`321.70 ms` p95); warm paged CoW path |
| **Exact `10,000 × 768d` vector search** *(CLI)* | **14.08 ms** p95 (`3.11 MiB` RAM) | Zero approximations; `2.39 × 10⁻⁸` max delta vs Python `f64` |
| **Isolated SIMD cosine kernel** | **1.61 ms** p95 | Pure Blood `f32×4` SIMD + `f64` reduction, zero C vector deps |
| **Snapshot on 1 GiB DB** | **4.5 KiB** overhead | O(1) reference pin — zero row copies |
| **Versioned history stream** *(100k edits)* | **248k rows/s** *(v0.1 append)* / **0.88 s** *(v0.4.1 durable 10k-row batches)* | [BloodDB with built-in history](benchmarks/results/v041.md) took about twice as long as [C SQLite with an indexed history table](benchmarks/results/native_summary.md) (`0.43 s`). Python SQLite JSONB took `1.17 s`. Both SQLite runs used `synchronous=OFF`. |
| **Compaction** *(100k single-row commits)* | **192 MiB → 89 MiB** *(full history)* / **18 MiB** *(`--keep-last 10000`)* | Rebuilds packed 4 KiB CoW pages cleanly in `1.3–2.1 s` |
| **External runtime dependencies** | **0** *(only `libSystem`)* | Single native binary — no JVM, Node, .NET, Python, or daemon |

---

## How BloodDB Compares

No database wins everything. Here is the honest, plain-language breakdown (see the full analysis in [**Why BloodDB (`docs/why-blooddb.md`)**](docs/why-blooddb.md)):

| Capability | **BloodDB** | **SQLite** | **Dolt** | **TerminusDB / SirixDB** | **LanceDB** |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Single local file, zero server | **Yes (`.bdb`)** | Yes | No (dir/server) | No (server/JVM/Prolog) | Directory or object storage |
| Built-in revision history & `restore` | **Native** | DIY tables/triggers | Native (SQL) | Native | Table versions |
| Writable branches, `diff` & 3-way `merge` | **Native** | No | Native (SQL) | Native | Writable branches, Enterprise diff and column cherry-pick |
| JSON + Text + Bytes + Vectors + Graph in 1 tx | **Native** | Extensions / DIY | No | Graph/JSON only | Vectors/tables |
| Zero-dependency native binary + WASM | **Yes** | Yes (C lib) | Heavy Go binary | Heavy runtime | Embedded SDKs |
| Complex ad-hoc SQL & multi-writer OLTP | **No** *(by design)* | **SQLite wins** | **Dolt wins** | Query DSL | Analytical |

**Pick BloodDB** when you want Git-safe local state or branchable AI-agent memory in one file. **Pick SQLite or DuckDB** when you need full relational SQL or heavy OLAP analytics.

---

## Agent-First: Drop-In Skill for AI Agents

Humans rarely want to hand-manage branches, optimistic locks, and versioned embeddings via CLI. **AI agents do.**

Give a compatible client the [BloodDB skill](skills/blooddb/SKILL.md) for a `snapshot → branch → atomic batch → diff → guarded merge` workflow. The skill describes the CLI, MCP tools, Python bindings and Node SDK. Configure [MCP](mcp/README.md) separately to provide tool access.

```sh
# Copy or link the skill into your agent's skills folder
ln -s "$(pwd)/skills/blooddb" ~/.agents/skills/blooddb
```

---

## Quick Start

Install Python 3, Make and curl. On macOS arm64, install the Xcode Command Line Tools. Linux native CLI builds require Clang 16+ and glibc 2.27+. Linux WASM builds require Clang and LLD 19+ with `wasm-ld`. Use Node 22 for JavaScript tests. See [platform prerequisites](docs/platforms.md) for CPU requirements, LLVM paths and Linux arm64 setup.

```sh
git clone https://github.com/0xkernveil/BloodDB.git
cd BloodDB

make bootstrap    # downloads pinned Blood 0.0.28 compiler into build/toolchain (SHA-256 verified)
make build        # compiles standalone native ./build/blooddb
make demo-memory  # runs end-to-end versioned agent memory walkthrough
```

### 30-Second Branch, Diff & Guarded Merge

```sh
b=./build/blooddb
db=notes.bdb

"$b" init "$db"
"$b" put "$db" task '{"state":"open","owner":"Sam"}'
"$b" snapshot "$db" create original

# Isolate an agent's edits on its own branch
"$b" branch "$db" create agent-1 --snapshot original
"$b" put "$db" task '{"state":"open","owner":"Jo"}' --branch agent-1

# Meanwhile, main moves forward on a different field
"$b" put "$db" task '{"state":"done","owner":"Sam"}'

# Inspect, preview, and merge only if neither branch moved since review
"$b" review "$db" agent-1 --into main --protect system/
"$b" diff "$db" main agent-1 --values
"$b" merge "$db" agent-1 --dry-run
"$b" merge "$db" agent-1 --json-fields --if-head 5 --if-source 4

"$b" get "$db" task                      # {"owner":"Jo","state":"done"}
"$b" get "$db" task --snapshot original  # {"state":"open","owner":"Sam"}
"$b" verify "$db"
```

To [read the same keys across branches](docs/branches.md#reading-keys-across-branches) in one call, use `blooddb get-many notes.bdb --branches main,agent-1 --keys task,meta`. Each row includes the branch head and whether the key was found.

### Search a version of your data

```sh
"$b" search "$db" --text done
"$b" search "$db" --text open --snapshot original
"$b" search-diff "$db" --from snapshot:original --to branch:main --text open
"$b" bisect "$db" --text open --expect task --top 1
echo '{"id":"open-tasks","text":"open","relevant":["task"]}' |
  "$b" eval "$db" --suite-stdin --compare snapshot:original branch:main
```

[BM25 search](docs/query-engine.md#text-and-hybrid-search) reads UTF-8 text and nested JSON string values on any format 2 file. Add a query embedding in a memory-enabled file to combine lexical and exact cosine ranks. Both scans use the same view and key prefix. Search builds no persistent index.

### Versioned Agent Memory (Docs + Vectors + Graph in One Atomic Write)

```sh
"$b" init memory.bdb --memory
"$b" batch memory.bdb --atomic <<'JSONL'
{"op":"put","id":"guide","doc":{"title":"Local installation guide","team":"docs"}}
{"op":"vector","id":"guide","vector":[1,0,0]}
{"op":"put","id":"faq","doc":{"title":"Questions","team":"docs"}}
{"op":"vector","id":"faq","vector":[0.6,0.8,0]}
{"op":"edge","from":"guide","relation":"links","to":"faq","doc":{"weight":0.8}}
JSONL

"$b" snapshot memory.bdb create baseline
"$b" branch memory.bdb create experiment
"$b" vector memory.bdb put faq '[0,1,0]' --branch experiment

# Fuse the BM25 and cosine rankings, or inspect a revision with BM25 alone
"$b" search memory.bdb --text installation --vector '[1,0,0]' --branch experiment
"$b" search memory.bdb --text questions --at 3

# Compare semantic search on the draft branch vs. the pinned baseline
"$b" vector memory.bdb search '[1,0,0]' --branch experiment --limit 2
"$b" vector memory.bdb search --id guide --snapshot baseline
"$b" edge memory.bdb list faq --incoming

# Get the guide, its explanation and the linked FAQ at the same snapshot
"$b" context memory.bdb --text installation --vector '[1,0,0]' --limit 1 \
  --snapshot baseline --where team=docs --explain --hops 1 --relation links
"$b" blame memory.bdb guide --snapshot baseline
```

---

## Build targets

| Target | Build Command | Output |
| :--- | :--- | :--- |
| **Native CLI** | `make build` | Standalone `./build/blooddb` |
| **C & Python** | `make bindings` | C header, `libblooddb.a`, `.dylib` on macOS or `.so` on Linux, [Python client](bindings/python/blooddb.py) |
| **Browser / Node WASM** | `make wasm` | `build/blooddb.wasm` and identical Studio pages at `build/playground.html`, `site/index.html` and `docs/playground/index.html` |
| **[Agent tools](mcp/README.md)** | `make build bindings` | `python3 mcp/blooddb_mcp.py --db /absolute/data/agent.bdb` |
| **[Node ESM + types](bindings/node/README.md)** | `make build` or `make wasm` | `openCli(path)` or `await openWasm()` from `./bindings/node/blooddb.mjs` |

---

## Experimental limits

We publish limits upfront so you never hit surprises:

- **File links:** Opening an existing file for mutation fails with `ERR_IO` if the locked descriptor reports zero or multiple hard links. Keep the directory trusted against concurrent link changes.
- **Platforms:** Blood `0.0.28` is pre-alpha. The full suite passed locally on macOS arm64. Hosted Linux x86-64 and arm64 CI for this pin is pending a PR, push to `main`, or manual dispatch. See the [platform matrix](docs/platforms.md). Windows is unverified.
- **Single writer per file:** Cooperative shared read locks + exclusive write lock (fails immediately on contention by default; `--lock-timeout-ms` may wait up to 60000 ms; use branches + `--if-head` for multi-agent workflows).
- **Plaintext local storage:** Files, histories, dumps, and backups are unencrypted. Do not store secrets; deletion appends a tombstone and preserves prior revisions until `compact --keep-last`.
- **Exhaustive vector search:** Exact cosine scan over selected branch/prefix (`14.08 ms` p95 on `10k × 768d`), no ANN index yet; your app supplies embeddings.
- **Physical power loss untested:** Simulated crash/fault injection (`SimDisk`, process kills, torn tails, ASan/UBSan) all pass, but physical SSD power-cut testing has not been performed.

---

## Verify Everything Yourself

```sh
make test             # Blood checks, Python discovery and 3,000 differential operations
make test-all         # adds C ABI, Python bindings, WASM, Node SDK and indexed history
make test-mcp         # real stdio client/server tests with the C ABI and CLI
make test-wasm        # native interchange and three guided demos in Node
make test-node        # shared CLI and WASM SDK tests
make test-node-types  # strict NodeNext checks with TypeScript 6.0.3
make test-playground  # Chrome + Playwright offline playground suite
make sanitize         # AddressSanitizer (LLVM 22) + UBSan verification
make benchmark-retrieval  # measured search, regression, session and grouped history workloads
make benchmark        # reproduces M4 storage, history, compaction & SIMD search measurements
```

## Documentation Map

- [**MCP clients**](mcp/README.md) · [**Node SDK**](bindings/node/README.md) · [**macOS and Linux**](docs/platforms.md) · [**Changelog**](CHANGELOG.md)
- [**Agent Skill (`skills/blooddb/SKILL.md`)**](skills/blooddb/SKILL.md) — drop-in guide for AI agents
- [**Why BloodDB (`docs/why-blooddb.md`)**](docs/why-blooddb.md) — plain-language comparison vs SQLite, Dolt, DuckDB, TerminusDB & vector DBs
- [**Branches, Merge & Retention**](docs/branches.md) · [**Versioned Agent Memory**](docs/memory.md) · [**Embedding (C / Python / WASM)**](docs/embedding.md)
- [**Format 2 Specification**](docs/format-v2.md) · [**Architecture**](docs/architecture.md) · [**Path C Decision (ADR-006)**](docs/decisions/ADR-006-embedded-versioned-evolution-path-c.md)
- [**Validation Record**](docs/validation.md) · [**v0.8.0-dev measurements**](benchmarks/results/v080-dev.md) · [**v0.4.1 measurements**](benchmarks/results/v041.md) · [**Security Model**](SECURITY.md)

## License

MIT — see [LICENSE](LICENSE).
