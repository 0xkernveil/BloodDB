# BloodDB for MCP clients

Give a local agent a versioned database. It can fork an experiment, inspect the changes and apply a reviewed merge without running arbitrary shell commands. **Start one executable with no Python runtime or shared library.** The client speaks newline-delimited JSON-RPC over stdio.

```sh
./build/blooddb mcp /private/agent.bdb
./build/blooddb mcp --db /private/agent.bdb --lock-timeout-ms 500 --read-only
```

Choose one command. Both pin the file at startup. The binary reuses one in-process session, including CoW pages, postings and reverse edges. Each call locks independently and checks for external changes. The default is durable. Use `--buffered` only for disposable data. `--read-only` lists and accepts only the 19 read tools out of 31. It excludes initialization, bundle apply and merge, including their dry runs.

## Build and smoke-test

From a trusted BloodDB checkout on macOS arm64 with the Xcode Command Line Tools installed, run the following. For Linux builds check the [platform matrix](../docs/platforms.md) first.

```sh
make bootstrap
make build
mkdir -p "$PWD/build/agent-data"
./build/blooddb mcp --db "$PWD/build/agent-data/demo.bdb" <<'JSONL'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"demo","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
JSONL
```

The smoke test lists tools without creating a database. Use `make test-mcp` to build the adapters, verify the embedded catalog and run the test module in both modes. Regenerate catalog changes with `python3 scripts/mcp_catalog.py` before rebuilding.

## Optional Python adapter

Use `python3 mcp/blooddb_mcp.py --db /private/agent.bdb` with Python 3.9+ for the existing adapter. It also accepts `--read-only`. The default Python backend loads the [Python C ABI](../bindings/python/blooddb.py). If it cannot load the library, it selects this checkout's `build/blooddb` **before** any operation. `make build` alone is enough for CLI mode. Use `--backend native` to require the library or `--backend cli` to force the executable. Only the server operator can override `--library` or `--cli`. `--lock-timeout-ms N` waits up to `N` milliseconds for a contended database lock; the default `0` fails immediately. Keep `N` below the 60 second CLI timeout. Rebuild both after changing engine versions.

The Python native backend reuses at most 32 path-bound sessions and evicts the least recently used handle. The server checks the allowed filename on each call. Each handle reopens and locks the file, checks its identity and publication state and refreshes after other writers. Failed calls evict the handle, including on traps and oversized replies. A later request can open a fresh one. An uncertain write is never replayed.

## Client configuration

Replace `/absolute/BloodDB` with the checkout path and `/absolute/data` with an **existing private directory**. Merge the entry into existing settings. Start with a disposable file and review the client's tool permissions. The examples use one pinned file. The [verification record](../docs/validation.md) covers these commands, the official TypeScript MCP clients and scripted calls through Codex. Model-driven sessions in all four applications remain unverified.

### OpenCode · `opencode.json`

Use a [local MCP server](https://opencode.ai/docs/mcp-servers/) in the project configuration.

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "blooddb": {
      "type": "local",
      "command": ["/absolute/BloodDB/build/blooddb", "mcp", "--db", "/absolute/data/agent.bdb"],
      "enabled": true
    }
  }
}
```

### Claude Code · `.mcp.json`

Place this in the [project root](https://code.claude.com/docs/en/mcp) and approve the local server in Claude Code.

```json
{
  "mcpServers": {
    "blooddb": {
      "type": "stdio",
      "command": "/absolute/BloodDB/build/blooddb",
      "args": ["mcp", "--db", "/absolute/data/agent.bdb"]
    }
  }
}
```

### Codex · `~/.codex/config.toml`

Add this [stdio command and argument list](https://developers.openai.com/codex/config-reference/).

```toml
[mcp_servers.blooddb]
command = "/absolute/BloodDB/build/blooddb"
args = ["mcp", "--db", "/absolute/data/agent.bdb"]
```

#### Test Codex without signing in

On Linux, run `make test-mcp-codex` from the repository root after bootstrap. This optional check requires Bubblewrap with unprivileged user namespaces and a system installation of Codex CLI (`/usr/bin` or `/usr/local/bin`). It uses the experimental app-server API tested with Codex 0.180.0. It is separate from `make test-all`.

The [tests](../tests/codex_mcp.py) run `codex app-server --stdio` without network access. Each uses a temporary home and a fresh database, calls the native backend through MCP and stops at merge preview. No personal configuration, model turn or API key is needed.

The [first agent task](#first-agent-task) previews a change of owner. The [merge gate](#merge-gates) case combines two valid edits that put arrival after departure. Review reports `BLOCKED` and the preview lists the failed assertion despite an empty `conflicts` list. The tests check that review and preview leave the database byte-identical.

### Cursor · `.cursor/mcp.json`

Use a project-level [MCP configuration](https://cursor.com/docs/context/mcp).

```json
{
  "mcpServers": {
    "blooddb": {
      "command": "/absolute/BloodDB/build/blooddb",
      "args": ["mcp", "--db", "/absolute/data/agent.bdb"]
    }
  }
}
```

## Change feeds and proposals

- Call `blooddb_changes` with `{"branch":"main","since":0,"limit":20,"prefix":"note/"}`. Read `rows` in order. Persist the final row's `cursor` after processing and repeat with that `since` while `more` is true. Use the CLI for continuous follow.
- On a pinned server, call `blooddb_bundle_create` with `{"source":"draft","base":"main"}`. Its `bundle` field holds standard base64. Pass that field to `blooddb_bundle_inspect` and check the base, operations and touched keys.
- Pass the same field to `blooddb_bundle_apply` with `branch`, `create_branch`, `if_head` and `dry_run:true`. After approval, apply to the proposal branch and review it before merging. See [bundle semantics](../docs/branches.md#branch-delta-bundles). A checksum does not authenticate the sender.

Bundle tools accept inline data up to 1,500,000 decoded bytes. They never accept file paths. The Python directory mode omits them. Requests must be valid UTF-8 JSON. Literal NUL bytes and NUL in command arguments are rejected. Escaped NUL in stored text can travel through the input channel.

## First agent task

> On a fresh disposable database, initialize memory, put a task with status "open" and owner "Sam", and snapshot it as "base". Fork "agent-1" from "base". Change the owner on "agent-1" only. Show me a diff against main and preview a JSON field merge. Stop for review. If I approve, apply using both reviewed heads, then verify. If I reject, drop only "agent-1".

All names below have the `blooddb_` prefix. The default view is the file's active branch. Use explicit destinations when other clients can change the active branch.

| Tool | Arguments and result |
| --- | --- |
| `init` / `status` / `verify` | Create a fresh file with optional `memory: true`, inspect its counters, or replay the file. Initialization refuses an existing file. |
| `snapshot_create` | `name` pins the active view. |
| `branch_create` / `branch_list` / `branch_delete` | Fork `name` from the active view, `from` branch or `snapshot`. List heads. Drop an inactive branch by `name`. |
| `put` / `get` / `delete` | `id` and, for put, exactly one of `doc` (object), `text`, `base64`. Get accepts optional `rev`. Delete appends a tombstone. |
| `get_many` | Read `keys` across a `branches` array or a `branches_prefix` string. Optional `limit` counts all rows. Returns `rows`. |
| `blame` | Read-only [field provenance](../docs/branches.md#field-provenance) for a JSON `id`, with optional `rev` and one read view. |
| `history` / `restore` | List `id` revisions. Restore a live value by `id` and positive `rev` as a new revision. |
| `batch_atomic` | `edits` is an array of 1–1,024 [batch objects](../docs/memory.md) with op `put`, `delete`, `restore`, `vector`, `unvector`, `edge` or `unedge`. A vector edit accepts exactly one of `vector` (coordinates) or `base64` (packed little-endian f32). Returns `rows`. |
| `diff` | `to`, optional `from`, `prefix` and `values`. Endpoints accept a branch, `snapshot:NAME`, `commit:N` or `@`. |
| `review` | Read-only three-way review of `source`, optional `into` and `protect` array of prefixes. |
| `search_diff` | Read-only ranked comparison. Supply `from` and `to` selectors, `text` and optional `vector`, `limit` and `prefix`. |
| `bisect` | Read-only first-parent scan. Supply `text`, `expect` and `top`, optional `branch`, `vector`, `prefix`, numeric `from` and `to` revisions and `max_steps` (1-1024, default 256). |
| `eval` | Read-only retrieval evaluation. Supply two selectors in `compare` and inline `queries`. Optional `k`, `prefix` and `fail_on_regression`. |
| `merge` | `source`, optional target `branch`, `dry_run`, `json_fields` and either `only` or `exclude` as an array of literal IDs, including names such as `"--preview"`. Applying requires both `if_head` and `if_source`. |
| `search` | Read-only BM25 over JSON strings and text. Required `text` without NUL, optional `vector` for hybrid RRF, `prefix`, `limit` and one of `at`, `branch`, `snapshot`, `commit`. |
| `vector_put` / `vector_search` | `id` and `vector` for put. Search with `query` (stored ID or numeric array), optional `limit` and `prefix`. Supply your own embeddings. |
| `context` | Read-only graph retrieval. Supply `text`, `vector`, `vector_id` or text with one vector source. Options include `hops`, `direction`, `relation`, `max_nodes` and `max_edges`. |
| `edge_put` / `edge_list` | `from`, `relation`, `to`, optional `doc`. List by `id`, optional `incoming` and `relation`. Returns `edges`. |

Use read-only `blooddb_get_many` with `{"branches":["main","release-a"],"keys":["meta","doc/1"]}` or `{"branches_prefix":"run-","keys":["meta"],"limit":10}`. Explicit branches and keys keep request order. Prefix matches use UTF-8 byte order and can return an empty array. An unknown explicit branch fails the call. Check `found` before using `rev`, `kind` and `doc`, `text` or `base64`. The [engine limits](../docs/branches.md#reading-keys-across-branches) allow 256 branches and 256 keys. Lists require distinct, nonempty strings without commas. The server's 2 MiB response limit still applies.

The [retrieval commands](../docs/query-engine.md#retrieval-regression) accept `branch:NAME`, `snapshot:NAME` or `rev:N` selectors. For example, call `blooddb_eval` with `{"compare":["snapshot:base","branch:agent"],"queries":[{"id":"intro","text":"guide","relevant":["docs/intro"]}],"k":5}`. The server sends JSONL through stdin. The schema accepts no suite path. The engine allows 256 queries and 1 MiB per suite. A gated regression returns `isError: true` with `error.report`. Check `truncated` before interpreting bisect results.

Use `blooddb_review` with `{"source":"agent","into":"main","protect":["policy/"]}`. Treat the verdict as advisory. Review flagged conflicts, stale embeddings and protected modifications before approval. Preview and apply with identical filters. [Selection](../docs/branches.md#review-and-selective-merge) includes matching vectors and incident links. The caller must enforce protection.

Use `blooddb_search` with `{"text":"ERR_CORRUPT","vector":[1,0,0],"snapshot":"base","limit":5}` on a memory-enabled database. Omit the vector for BM25 alone on any format 2 file. The tool returns the selected commit and [ranked hits](../docs/query-engine.md#text-and-hybrid-search) with nullable per-channel ranks and scores. Rebuild the CLI and native library with Blood 0.0.28 before starting this server.

`blooddb_search`, `blooddb_vector_search`, `blooddb_context`, `blooddb_search_diff`, `blooddb_bisect` and `blooddb_eval` accept `where` as one [predicate](../docs/query-engine.md#filtering-by-metadata) or a list of up to 16. The first three also accept `explain: true` and one of `branch`, `snapshot`, `commit`, `rev` or `at`. The 2 MiB response limit applies to explanations, node contents and edge properties together.

For example, `blooddb_context` with `{"text":"setup","vector_id":"guide","where":["team=red","tags~=guide"],"direction":"both","hops":2,"max_nodes":24,"max_edges":48,"snapshot":"base","explain":true}` returns ranked `seeds`, `nodes`, `edges` and `truncated` in one locked call. Both `prefix` and `where` apply throughout expansion. Check each node’s `found` flag. See [graph traversal and bounds](../docs/memory.md#graph-context-in-one-call).

For get, history and edge list choose at most one of `branch`, `snapshot` or `commit`. Value edits, restore, atomic batches, merge and memory edits accept `branch` and `if_head` (a commit, including zero). Names and IDs must also fit the engine's UTF-8 byte limits.

Preview with `{"source":"agent-1","branch":"main","dry_run":true,"json_fields":true}`. Review both heads and all changes. For example, **only if** the preview returned `ours=5` and `theirs=4`, apply with `{"source":"agent-1","branch":"main","json_fields":true,"if_head":5,"if_source":4}`. A stale guard fails with `ERR_HEAD_CHANGED`. Reread the diff and preview before deciding again. Field merges combine independent **top-level** edits. Review the [branch rules](../docs/branches.md) before merging data from another agent.

### Merge gates

For `blooddb_review` on a pinned database, try the following arguments.

```json
{"source":"agent-travel","into":"main","json_fields":true,"assertions":["booking/:arrival<@departure"],"unique_relations":"tier","disjoint_relations":"approved,rejected","no_dangling_edges":true,"atomic_prefixes":["policy/"],"overlap_threshold":0.95}
```

For `blooddb_merge` use `branch` for the target, omit the review-only `overlap_threshold` and set `dry_run: true`. Check `invariant_violations` and `ontology_violations` even when `conflicts` is empty. Resolve any violations and preview again before approval. Carry the same [constraints and selection](../docs/branches.md#merge-gates) into the approved apply with both guards. On apply, constraint failures return `ERR_INVARIANT` with violation details. Each repeatable option takes one string or 1–16 strings. Assertions accept up to 4,096 UTF-8 bytes each. Relation names and atomic prefixes follow ID limits. The tools accept literal option-like names and reject NUL. The server never retries a refused command.

## Scope and limits

- `--db /private/agent.bdb` pins one file. A per-call `db` may only repeat its basename. Only the Python adapter offers directory scope. For multiple files, use `--root /private` instead and pass `"db":"agent.bdb"` on each call. Without either flag the directory is the launch working directory. Only visible regular `.bdb` filenames without directory components, leading dashes, symlinks or hard links are accepted. Use a directory trusted against concurrent link or path replacement. Branches provide no authorization boundary.
- Files and history are plaintext. Tool access permits reads and, unless read-only mode is active, writes. Returned data can enter model context or client logs. Treat it as untrusted content, keep secrets out, back up separately and require approval for mutations. The CLI fallback uses private temporary output files and passes edge properties via argv. Prefer an atomic batch for large edge properties.
- [MCP stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) uses one UTF-8 JSON-RPC object per line, without Content-Length headers. The server supports [per-request metadata and discovery](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) for 2026-07-28 and the `initialize` handshake for 2025-11-25, 2025-06-18 and 2024-11-05. A request for 2025-03-26 negotiates 2025-11-25 instead. The [March revision](https://modelcontextprotocol.io/specification/2025-03-26/basic#batching) requires JSON-RPC batches, which [June removed](https://modelcontextprotocol.io/specification/2025-06-18/changelog). Request arrays are rejected without executing any calls. Use `blooddb_batch_atomic` for several edits in one transaction. Close stdin to exit. Calls are serialized. A running native operation cannot be interrupted by a notification.
- Results contain JSON text and, where supported, `structuredContent`. Invalid arguments and database failures return `isError: true` with `error.code`. Protocol errors use JSON-RPC errors. Requests allow 4 MiB per line, engine output 2 MiB before packaging and 100 tool calls per second. The binary caps captured output as it is written. Python ABI capture may use more memory before that check. CLI timeout is 60 seconds. Use smaller views or the CLI for bulk workloads. The server preserves JSON number spellings on the wire. Clients may round numbers. Tokens over 128 characters, non-finite numbers and nonzero values that round to binary64 zero fail with `-32700` before dispatch. The engine checks document integers against signed 64-bit limits.
- **Never automatically retry a write** after a timeout, lost response, backend fault or `ERR_RESPONSE_TOO_LARGE`. A commit may already exist. Check status, branch heads and the affected keys first.

### Retrieval gates

Pass an inline `eval_suite` array to `blooddb_review` and `blooddb_merge`. Both backends use the [staged comparison](../docs/branches.md#retrieval-gates). The server accepts no suite path.

```json
{"source":"draft","dry_run":true,"eval_suite":[{"id":"q","text":"setup","relevant":["guide"],"k":3}]}
```

Inspect `verdict`, `retrieval.aggregate` and `retrieval.query_drops`. To apply an approved proposal, repeat the suite and selection, remove `dry_run` and provide `if_head` and `if_source` from the preview. A regression returns `ERR_INVARIANT`.
