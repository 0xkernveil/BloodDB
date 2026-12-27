# Why BloodDB? (Plain-Language Comparison)

Most database benchmarks drown you in synthetic micro-ops per second while ignoring the real question: **what problem disappears when you drop this into your project?**

BloodDB exists for one specific job that existing tools make surprisingly painful: **giving local apps and AI agents a single file they can branch, diff, merge, search, and roll back — without running a database server.**

---

## The Problem in One Sentence

When an AI agent (or a local tool) writes to SQLite, JSON files, or a local vector store, **a bad write immediately overwrites good state.**

If you want safety, you end up building half a version-control system by hand:
- shadow tables and SQL triggers for history,
- custom scripts to compare "before vs. after",
- fragile file copies before risky runs,
- a separate vector store that falls out of sync with your documents.

**BloodDB makes Git-style safety a native property of one local `.bdb` file.**

---

## Where BloodDB Beats the Alternatives

### 1. BloodDB vs. SQLite
SQLite is the gold standard for relational SQL — we are **not** trying to replace it for general SQL apps.

**Where BloodDB wins immediately:**
- **Zero-schema versioning out of the box:** Every `put`, `delete`, and `restore` automatically preserves full history. No migrations, no history tables, no triggers.
- **Writable branches & 3-way merge:** Give an AI agent `branch create draft`, let it make 50 edits, inspect `diff --values`, and merge only accepted fields with `--json-fields --if-head`. SQLite has no native concept of branches or 3-way JSON merge.
- **Instant snapshots on huge files:** Pinning a named snapshot on a `1 GiB` BloodDB file adds **4.5 KiB** and touches zero data rows. Copying a 1 GiB SQLite file takes gigabytes of I/O.
- **Unified docs + embeddings + graph:** One atomic transaction updates a document, its `f32` embedding vector, and its knowledge-graph edges — and all three roll back or branch together.
- **Competitive raw speed on versioned workloads:** On a 100,000-mutation history workload on Apple M4, BloodDB hits **248k mutations/sec** (buffered) and **0.92 µs p50** in-engine point reads (vs. `2.00 µs` C SQLite JSONB / `4.21 µs` Python SQLite JSONB), while fresh CLI `get` on a **1 GiB** database takes **2.01 ms p95** in **2.11 MiB RAM**.

**When to pick SQLite instead:** You need complex SQL joins, aggregations, multi-table relational constraints, or decades of cross-platform battle-testing.

---

### 2. BloodDB vs. Dolt ("Git for SQL")
Dolt proved that versioned branching databases are hugely useful — especially for teams sharing relational SQL tables.

**Where BloodDB wins:**
- **Tiny single-file footprint:** BloodDB is **one standalone native binary** (linked only to `libSystem`) operating on **one `.bdb` file**, with `~2–3 MiB` RSS per CLI call and a **WebAssembly build that runs offline inside Chrome**. Dolt carries a heavyweight Go binary, MySQL server layer, and multi-file repository directory.
- **Schema-free + multi-payload:** Store JSON, UTF-8 text, raw binary blobs, `f32` vectors, and directed graph edges side by side without defining SQL tables first.
- **Built-in agent memory:** Branchable embeddings and directed graph links live right inside the same commit DAG.

**When to pick Dolt instead:** You need MySQL wire compatibility, SQL queries over structured tables, or remote push/pull sync across a team.

---

### 3. BloodDB vs. TerminusDB & SirixDB
TerminusDB (Prolog + Rust) and SirixDB (Java/JVM) are serious versioned JSON/graph engines.

**Where BloodDB wins:**
- **Zero runtime tax:** No JVM startup, no Prolog server, no Gradle/Docker stack. BloodDB opens a 1 GiB file, verifies its path, and returns a key in **2.01 ms**.
- **Embeddable everywhere:** Call it as a shell CLI, link it via C ABI, import it in Python with zero child processes (`ctypes`), or drop the `.wasm` module directly into a browser.

**When to pick TerminusDB / SirixDB instead:** You need a full enterprise knowledge-graph server with WOQL/Datalog or XQuery/JSONiq.

---

### 4. BloodDB vs. Chroma / LanceDB / Local Vector Stores
Vector databases excel at large-scale ANN search across millions of embeddings. [LanceDB supports writable table branches](https://docs.lancedb.com/oss/v0-42-0/tables/branching) for isolated edits and index experiments.

**Where BloodDB wins:**
- **Exact search with Git-style time travel:** Run the *exact same* cosine search against `main`, an experimental agent branch, and a pinned historical `snapshot` — in **14.08 ms p95** across **10,000 × 768d** vectors using **3.11 MiB RAM** and zero approximation error (`2.39 × 10⁻⁸` max delta vs. `f64`).
- **Review related changes together.** Documents, embeddings and graph edges can commit atomically in a single file. Their lifetimes are independent. Use `review` to check for stale embeddings, and `search-diff`, `bisect` and `eval` to inspect the effect on retrieval.
- **Zero Python dependency hell:** Pure Blood SIMD engine — no massive ML runtime required just to store and search local agent memory.

**When to pick Chroma / LanceDB / Qdrant instead:** You have millions of vectors and need approximate nearest-neighbor (HNSW/IVF-PQ) indexing or distributed clustering.

---

### 5. BloodDB vs. Plain JSON / JSONL Files
Plain files are great until they grow or corrupt.

**Where BloodDB wins:**
- **13,000× faster indexed lookups:** On 100k documents, linear JSONL scanning takes **27.49 ms p50** per lookup; BloodDB's indexed `get` takes **~2 ms** even as a fresh CLI process on a **1 GiB** file (**0.92 µs** in-engine).
- **CRC32C integrity & crash recovery:** Every header, record frame, CoW page, and dual superblock is checksummed. Torn writes never silently corrupt your data; `verify`, `recover`, and `repair` catch and isolate damage deterministically.

---

## Summary: The BloodDB Sweet Spot

| If you are building… | Why BloodDB clicks |
| :--- | :--- |
| **Autonomous / coding AI agents** | Branch per task, atomic doc+vector+edge memory, diff before merging into main memory, instant rollback. |
| **Local-first apps & CLI tools** | Full undo/history/snapshots in a single `.bdb` file without writing a single SQL migration. |
| **Reproducible pipelines & test fixtures** | Pin a 4.5 KiB baseline snapshot, run N experiments in parallel branches, compare exact diffs. |
| **In-browser local tools** | Same storage engine compiled to WebAssembly with native `.bdb` file import/export. |

All measured figures above come directly from [`benchmarks/results/v041.md`](../benchmarks/results/v041.md) and [`benchmarks/results/native_summary.md`](../benchmarks/results/native_summary.md) on Apple M4.
