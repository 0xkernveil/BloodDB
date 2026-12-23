# BloodDB Positioning & Pitch

**Release:** `v0.4.1 experimental` · MIT License · Written in [Blood](https://github.com/anomalyco/blood) (`0.0.19`)

---

## One-Liner

> **BloodDB — SQLite's simplicity meets Git's safety. A single-file, branchable embedded database and versioned memory store for AI agents, written from scratch in Blood.**

---

## The Core Story

AI agents are great at generating changes and terrible at knowing when they broke something. Yet almost every local storage layer forces an awkward choice:

- **SQLite / JSON files:** simple, fast, single-file — zero native branching, diffing, 3-way merge, or rollback.
- **Dolt / TerminusDB / SirixDB:** real version control — heavy server/runtime footprint.
- **Local vector stores:** semantic search — no transactional Git workflow across documents, embeddings, and graph edges.

**BloodDB closes that gap in one `.bdb` file:**
1. **Pin a baseline** (`snapshot create baseline` — `4.5 KiB` on a `1 GiB` DB).
2. **Sandbox an agent** (`branch create agent-1`) where it writes JSON, text, bytes, `f32` embeddings, and directed graph edges atomically (`batch --atomic`).
3. **Review and merge** (`diff --values`, `merge --dry-run`, `merge --json-fields --if-head ... --if-source ...`).
4. **Search across time** — run exact SIMD cosine search on `main`, a draft branch, or any past snapshot in **14.08 ms p95** (`10k × 768d`, `3.11 MiB` RAM).

---

## Target Audiences

1. **AI Agent Builders & Toolmakers:** Give agents safe scratchpads and versioned long-term memory (docs + vectors + knowledge graph) with a drop-in [`skills/blooddb/SKILL.md`](../skills/blooddb/SKILL.md) and zero-subprocess Python bindings.
2. **Local-First & CLI Developers:** Ship undo history, snapshots, and safe config/artifact merges in one `.bdb` file — accessible from CLI, C ABI, Python, and offline WebAssembly.
3. **Systems & Blood Language Enthusiasts:** One of the first real-world embedded storage engines built on Blood `0.0.19` — featuring dual superblocks, 4 KiB CoW pages, CRC32C framing, `f32` SIMD cosine search, and deterministic fault-injection testing.

---

## Non-Negotiable Messaging Guardrails

- **Independent project:** Always state clearly that BloodDB is an independent MIT project built in Blood, not officially affiliated with Anomaly.
- **Honest benchmarks only:** Quote verified Apple M4 numbers (`2.01 ms` p95 on `1 GiB`, `14.08 ms` p95 on `10k × 768d`, `4.5 KiB` snapshots, `248k/s` buffered history mutations) and never hide where SQLite, Dolt, or ANN vector DBs win.
- **Explicit experimental status:** Blood `0.0.19` is pre-alpha; current builds are verified on macOS arm64; physical power-loss testing is not yet done; storage is plaintext local files.

---

## Краткое описание (RU)

**BloodDB** — встраиваемая однофайловая версионная БД на языке **Blood** (`v0.4.1 experimental`, MIT).

Даёт простоту SQLite (один файл `.bdb`, ноль серверов) и безопасность Git (мгновенные снимки за 4,5 КиБ, изолированные ветки для AI-агентов, `diff`, трёхстороннее слияние `--json-fields` и откат без потери истории), плюс опциональную версионную память (векторный SIMD-поиск и граф связей в тех же атомарных транзакциях). Доступна как CLI, C ABI, Python-клиент и оффлайн WebAssembly, с готовым агентским скиллом [`skills/blooddb/SKILL.md`](../skills/blooddb/SKILL.md).
