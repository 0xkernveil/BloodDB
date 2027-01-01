# Embedding BloodDB on macOS, Linux and the web

Both targets are built by [the binding script](../scripts/build-bindings.sh) from the same Blood storage and command sources as the native executable. They call the engine in-process. One-shot operations open and close one database, so batch small operations together. A native session handle keeps a verified view across commands and still locks only for the duration of each call. These interfaces are experimental.

For agents, use the [MCP setup guide](../mcp/README.md) to scope tool access to a private file. The [Node SDK](../bindings/node/README.md) offers the same high-level operations on an in-process WASM image or a native file via a CLI subprocess. Check the [platform matrix](platforms.md) before building.

## Change feeds and bundle bytes

Use `blooddb mcp DB` for a standalone [pinned stdio server](../mcp/README.md). For in-process use, the existing `blooddb_exec` and `blooddb_handle_exec` accept the following argument arrays. Native sessions still require their bound path in slot 1. WASM volume calls omit slot 1.

| JSON argv | Input | Result |
| --- | --- | --- |
| `["changes","notes.bdb","--since","0","--limit","10"]` | Empty | Mutation lines and one cursor summary |
| `["bundle-create","notes.bdb","draft","--base","main"]` | Empty | Raw binary delta |
| `["bundle-inspect","notes.bdb"]` | Delta bytes | JSON summary, no database open |
| `["bundle-apply","notes.bdb","--create-branch","proposal","--dry-run"]` | Delta bytes | JSON application summary |

Python `Database` and `Session` share these methods.

```python
page = db.changes(branch="main", since=0, prefix="note/", limit=10)
cursor = page[-1]["cursor"]
delta = db.bundle_create("draft", base="main")
summary = peer.bundle_inspect(delta)
peer.bundle_apply(delta, branch="main", create_branch="proposal",
                  if_head=summary["base"]["commit"], dry_run=True)
```

Use `volume.rows(["changes", "--since", "0"])`, `volume.execute(["bundle-create", "draft"])` and `volume.json(["bundle-inspect"], delta)` in WASM. Use `volume.json(["bundle-apply", "--dry-run"], delta)` before any authorized application. Follow is CLI-only. See [cursor and base semantics](branches.md#change-feed). Provision enough output capacity and never retry an uncertain write.

## Native calls

```sh
make test-bindings
cc -std=c11 -Ibuild tests/embedded.c build/libblooddb.a -o build/client
```

`make bindings` produces `build/blooddb.h`, `build/libblooddb.a` and either `build/libblooddb.dylib` on macOS or `build/libblooddb.so` on Linux. For a Linux static link, add `-pthread -ldl -lm` after the archive above. The [C example](../tests/embedded.c) shows thread registration, error checking, snapshots, merge and binary data. The test links it both ways and independently opens its outputs with the CLI.

- Include the generated header. Register each calling thread with `blood_thread_enter()`, check the return value, and call `blood_thread_leave()` when done. After every call check `blood_last_trap_code()` before interpreting the result.
- `blooddb_exec` takes UTF-8 bytes for a JSON array of command arguments such as `["get","example.bdb","a","--raw"]`, an input byte slice for stdin, a `uint32_t` buffered flag (0 for Stable, 1 for buffered), and a caller-owned output byte slice. Use valid, non-overlapping buffers as the header specifies. Lengths exclude terminators. Avoid untrusted arguments, which can select native filesystem paths.
- `blooddb_open` takes the database path bytes and the same buffered flag, then returns a packed status. On success the low 32 bits are a nonzero handle. The file is opened lazily on the first command, so `init` can follow `blooddb_open`. `blooddb_handle_exec` runs one command on that handle with the same JSON argv form as `blooddb_exec`, including the bound path. Concurrent `blooddb_handle_exec` calls on one handle are serialized. `blooddb_close` waits for any in-flight command, then releases the handle. A closed, unknown or null handle returns `ERR_INVALID_ARG`. A process may keep at most 128 handles open. The handle does not keep an exclusive write lock between commands. Each call reopens the path, checks file identity and header UUID or format-2 `file_tag`, and refreshes cached metadata when another writer or a replaced file changed the generation. A leading `--lock-timeout-ms N` pair is accepted on `blooddb_handle_exec` the same way as `blooddb_exec`. A dead worker or protocol failure returns `ERR_IO` without raising `SIGPIPE`.
- The upper 32 bits of the result are the command exit code. The low 32 bits give output length in bytes. Zero status returns command output, otherwise a JSON diagnostic. If the result exceeds capacity the destination stays untouched. **The operation already ran.** Never retry a write solely to obtain a longer result. Use `--if-head` for conditional writes, `--atomic` when the entire batch must succeed and immutable views for repeatable reads.
- The native adapter captures output before copying it. Budget memory for results as well as storage. Use the CLI for large streaming exports. Native commands use the same cooperative nonblocking file locks as the CLI. Pass a leading `--lock-timeout-ms N` pair in the ABI argument array, or set `Database(..., lock_timeout_ms=N)`, to retry `WouldBlock` contention up to 60000 ms.

The [Python adapter](../bindings/python/blooddb.py) uses the dynamic library via `ctypes`.

```sh
PYTHONPATH=bindings/python python3 - <<'PY'
from tempfile import TemporaryDirectory
from blooddb import Database
with TemporaryDirectory() as folder:
    db = Database(folder + "/tasks.bdb")
    db.result("init")
    db.put("task", {"status": "open"})
    db.result("snapshot", "create", "base")
    db.result("branch", "create", "release-a")
    db.put("task", b"\x00\xff")
    print(db.get("task", "--snapshot", "base"))
    assert db.get("task") == b"\x00\xff"
    rows = db.get_many(["task"], branches=["main", "release-a"])
    assert [row["kind"] for row in rows] == ["bytes", "json"]
    assert db.get_many(["task"], branches_prefix="release-", limit=10) == rows[1:]
PY
```

`Database.execute` accepts raw stdin via `data=` and returns bytes. `result` decodes one JSON result. `put` maps a Python dict, string and bytes to JSON, text and bytes respectively. `get` returns exact payload bytes and can retry a large read. A concurrent writer may advance an unpinned view between calls. Branch and snapshot options are passed through to the engine. `Database(path, lock_timeout_ms=N)` retries contended locks for up to `N` milliseconds.

Set `capacity=` in bytes for larger responses. `Database.execute` and `Session.execute` require a nonnegative built-in `int`. Both reject `False` and `True` with `ValueError` before running the command. Integer `0` and `1` are valid. If the reply does not fit, `ResponseTooLarge` reports the command status and required size. Do not repeat a successful write to retrieve its reply.

Python merge filters take literal IDs. For example, `db.merge("agent", exclude=["--preview"], preview=True)` skips the key named `--preview` during a dry run.

`Session` is the reusable form of `Database`. Open it with `with Session(path) as db:` or call `close()` explicitly. Methods match `Database`, including `lock_timeout_ms`. Concurrent calls on one `Session` are serialized. The handle still observes later writes from another process or `Database` instance, and a closed session rejects further commands. A transport or oversized-frame failure poisons the handle so later commands return `ERR_IO` and `close()` still returns.

For [multi-branch reads](branches.md#reading-keys-across-branches), pass `["get-many","tasks.bdb","--branches","main,release-a","--keys","task"]` to `blooddb_exec`. Its output is NDJSON. Python returns a list of decoded rows from one call.

Check `row["found"]` before reading `rev`, `kind` or the value. Supply enough `capacity` up front (default 65,536 bytes). `get_many` raises `ResponseTooLarge` without retrying, so a call always observes one set of heads. Use `db.execute("get-many", "--branches", "main", "--keys", "meta")` for the original NDJSON number spellings.

### Checking a merge

`Database` and `Session` share the [merge gate options](branches.md#merge-gates). Use a string or a list of strings for each repeatable rule.

```python
rules = dict(json_fields=True, assertions=["booking/:arrival<@departure"],
             unique_relations="tier", disjoint_relations="approved,rejected",
             no_dangling_edges=True, atomic_prefixes=["policy/"])
review = db.review("agent-travel", into="main", overlap_threshold=0.95, **rules)
plan = db.merge("agent-travel", branch="main", preview=True, **rules)
# After checking both reports and approving the changes, pass the same rules
# with if_head=plan["ours"] and if_source_head=plan["theirs"] to db.merge.
```

C callers use the existing argv ABI, for example `["merge","travel.bdb","agent-travel","--json-fields","--assert","booking/:arrival<@departure","--dry-run"]`. WASM omits the database path. On a blocked apply, status 5 carries `ERR_INVARIANT` and violation details. The native session drops its cached view after a refusal and remains usable.

### Versioned retrieval

The v0.9.0 commands use the same JSON argv and status contract for `blooddb_exec` and `blooddb_handle_exec`. For example, `["context","notes.bdb","--text","setup","--snapshot","base","--where","team=red","--explain","--hops","2"]` performs retrieval and expansion in one call. The handle still requires its bound database path. No new C symbols or disk feature bits are needed.

```python
with Session("notes.bdb") as db:
    scope = ["team=red", "meta.priority>=2"]
    ranked = db.search(text="setup", vector=[1, 0], where=scope, explain=True)
    context = db.context(text="setup", vector_id="guide", snapshot="base", where=scope,
                         hops=2, direction="both", relation="ref", max_nodes=24, max_edges=64)
```

`Database` and `Session` accept a single predicate string or a list or tuple of 1–16 predicates in `search`, `context`, `search_diff`, `bisect` and `eval`. `rev=` and `at=` select a revision ceiling for all search modes and context. Use one view at a time. See [predicates and explanations](query-engine.md#filtering-by-metadata) and [graph budgets](memory.md#graph-context-in-one-call). A call to `context` defaults to a 2 MiB response buffer. Python does not retry it.

In the high-level Python API, pass string IDs, branch names and prefixes. An empty prefix selects every ID. Pass a boolean for `explain` and `fail_on_regression`. Numeric embeddings use an ordered iterable or packed little-endian bytes (`bytes`, `bytearray` or a byte `memoryview`). Sets and mappings are rejected to prevent accidental component reordering.

Use `db.blame("guide", snapshot="base")` to inspect [field origins](branches.md#field-provenance). The same command works as `["blame","notes.bdb","guide","--snapshot","base"]` on the C ABI.

Each native session caches up to 64 verified 4 KiB CoW pages, keyed by file tag, offset and page tag. Calls recheck file identity, metadata and publication slots under the command lock. A page hit still checks its expected depth and parent bounds. Alongside the active view, a session can keep one other verified read view with at most 512 pending rows. It resolves every name again before comparing the commit link. A write clears the extra view. Changed file metadata or publication slots invalidate the session's cached state. A session can also retain up to 2 MiB of Python response storage under the per-handle lock. Smaller requested capacities still apply. Larger responses use temporary storage. The cache and file checks assume cooperating writers and reliable filesystem metadata.

## WebAssembly

`make wasm` uses Blood 0.0.28 with a wasm-capable clang and wasm-ld. The script detects Homebrew LLVM 22 and LLD 22 on Apple Silicon. Set `LLVM_PREFIX` and `BLOOD_WASM_LD` for other installations. `make test-wasm` also needs Node with WebAssembly and Web Crypto (tested with Node 22).

```js
import {readFile} from "node:fs/promises";
import {createBloodDB} from "./bindings/wasm/volume.mjs";

const module = await WebAssembly.compile(await readFile("build/blooddb.wasm"));
const db = await createBloodDB(module);
db.json(["init"]);
db.json(["put", "task", "--type", "text", "--stdin"], "Ready");
const bytes = db.execute(["get", "task", "--raw"]);
const saved = db.image();
const copy = await createBloodDB(module, saved);
console.log(copy.json(["verify"]), copy.rows(["scan"]));
```

The [Blood memory layer](../bindings/blood/memory.blood) addresses one in-memory file. The stock threaded MemFs/Capture combination reached a `pthread_self` dependency on this wasm32 target. The replacement needs only six host hooks for file size, reads, writes, stdin, stdout and random bytes. The [JS adapter](../bindings/wasm/volume.mjs) owns a private byte array, supplies the implicit path, and reverts volume writes when a call throws. Successful calls have in-memory semantics only. There are no disk syncs, durable writes or cross-instance locks. Each image, input and aggregate output is limited to 64 MiB. A transaction can have lower limits. Memory usage can exceed the image size. Commands needing a second file, such as dump, load, compact and repair, belong on the native side.

<a id="offline-playground"></a>
## BloodDB Studio

[Open BloodDB Studio](https://0xkernveil.github.io/BloodDB/) or build a local copy. Run `make wasm`, then open `build/playground.html`, `docs/playground/index.html` or `site/index.html` directly in a modern browser. All three files include the same engine, CSS, JavaScript and synthetic data. No local server is needed. The [Pages workflow](../.github/workflows/pages.yml) publishes only the generated page after its tests pass.

Open or drop a format 2 `.bdb` file of up to 64 MiB. The engine verifies a copy in this tab. The page makes no network requests for data or dependencies. Save revision updates the in-memory image. Use **Download .bdb** to keep changes before closing the tab, resetting or loading another scenario.

- **Explorer & Timeline** filters keys, shows branch heads and snapshots, and scrubs complete commits by their ending revision. Historical views are read-only. The console accepts `merge agent --preview` and `merge agent --dry-run` while pinned. These compare branch heads. Use [inline filters](branches.md#review-and-selective-merge) for option-like IDs, for example `merge agent --only=--preview --dry-run`. Open History to append an earlier value reachable on the active branch as a new revision, even if the key was later deleted.
- **Memory Review** compares source and target branches, with optional comma-separated protected prefixes. Inspect the field changes and preview the selected IDs. Document filters also match vectors and incident edges. Studio checks both reviewed heads and requests JSON field resolution on merge. The protection list applies to this review in Studio. It does not impose a database access policy.
- **Search Lab** runs BM25, vector (clear the text input) or hybrid retrieval in the To view. Enable **Explain scores** for per-hit term statistics, cosine and reciprocal rank contributions. The prefix and [JSON predicates](query-engine.md#filtering-by-metadata) (one per line) apply to search, graph context, search diff, bisect and eval. Search diff and bisect require a text query. Compare `branch:name`, `snapshot:name` or `rev:N` views, including partial batches on the active branch. Bisect uses a separate branch picker and the engine's first-parent window. **Inspect culprit** opens the reported commit generation even if a later commit has the same revision. Eval compares the same two views using an editable [JSONL suite](query-engine.md#retrieval-regression) and reports Recall@K, MRR@K and NDCG@K.
- **Graph context** expands the selected Top K seeds in one [versioned read](memory.md#graph-context-in-one-call). In the RAG demo, choose the baseline snapshot, Top K 1 and two outgoing hops. Expand the first two neighbors to see the saved staging and canary documents. Lower the edge cap to 1 to see truncation.
- **Field history** in the Explorer console shows [top-level JSON field origins](branches.md#field-provenance) for the saved key at the selected branch, snapshot or timeline entry. It leaves unsaved editor contents intact.
- **Knowledge Graph** follows the Explorer view. The SVG shows up to nine nodes at once, prioritizing neighbors. Focus any node to inspect its document and all incoming and outgoing links.

Use **Demo scenario → Merge Gates (Write-Skew & Ontology)** to open Memory Review with a failed booking date check, contradictory customer tiers and similar pricing notes. Expand **Merge gates & overlap warnings** to change rules. Each textarea takes one entry per line. Run review again after edits. The selected preview recomputes findings, and Guarded merge reuses the same constraints.

The demo switcher replaces the Studio image after confirmation. **Guided Walkthroughs** runs each demo in its own WASM volume. Switch between light and dark modes, inspect the commands, or copy a demo into the editor after confirming replacement of its current contents.

- **AI Agent Gone Rogue** shows a fabricated receipt and refund. Drop the fork or remove the false data, review a JSON field merge and preserve an independent change on main.
- **Time-Travel & Key Restore** lets you select an earlier banner and append its value as a new revision. History remains available.
- **Branchable Vector + Graph Memory** changes a document, its vector and its links together. Compare exact cosine rankings and directed edges on two branches with different queries.
- **Time-Travel Search Bisect & Memory Review** uses the RAG Regression & Memory Review scenario. Follow the `deployment` query from rank one to a missing guide at revision 10. Detect a stale embedding, then merge only `release-notes` and check both queries again.

`make test-wasm` checks native file interchange, the embedded module and all five [scenario implementations](../tests/playground_guides.test.mjs) in Node. It exercises the bundled event handlers with simulated controls. Browser rendering is a separate check.

The console accepts a command without a database path. Quote JSON arguments using single quotes. The editor supports text, JSON and base64 for binary data. The lists page through 100 names at a time. Saving an unedited text value preserves a leading BOM and CRLF bytes. Edited text uses the textarea's normalized line endings. On Chrome with source-aware JSON parsing the console retains large integers and decimal spellings. Use `execute(["get", key, "--raw"])` to preserve original JSON bytes in JavaScript. `json` and `rows` decode numbers as standard JavaScript numbers. Use the CLI for large datasets and exact byte-oriented editing.

Optional browser acceptance uses a disposable Chrome profile, local files and no server.

```sh
npm --prefix "$PWD/build/qa" install --ignore-scripts --no-save --no-audit --no-fund playwright-core@1.65.1
make test-playground
```

[The check](../tests/playground.mjs) exercises the real embedded module, navigation, editing, read-only snapshots, branches, history, diff, HTML escaping, reset, download, independent native verification and reopen. It fails on page errors, non-local requests or horizontal page overflow. It writes screenshots to `build/qa/view-{1536,1366,390}.png`.

The following Chrome results apply only to the **v0.4.1 editor** tested on 2026-12-23. Browser acceptance of the Studio layout remains pending.

| Area | Observed result |
| --- | --- |
| Header | Black and red wordmark, divider and three file controls line up. The controls wrap on mobile. |
| Navigation | The branch selector, key selection and snapshots stay on the left at desktop widths. At 390 px they form horizontal rows above the editor. |
| Editor | Key, revision, line numbers and red and blue syntax colors match the sample. The editor retains its own scroll area. |
| Toolbar and console | The revision action and console command stay visible. The sample result also shows `priority` because the engine returns the complete document. |
| Footer | Green in-memory indicator and WebAssembly label remain visible at 1536×1024, 1366×768 and 390×844. |

## Retrieval gates

Both C entry points accept `["review","notes.bdb","draft","--eval-suite","-"]` or `["merge","notes.bdb","draft","--eval-suite","-","--preview"]` and UTF-8 JSONL input. The Python `Database` and `Session` wrappers encode query lists through the same ABI.

```python
suite = [{"id": "q", "text": "setup", "relevant": ["guide"], "k": 3}]
review = db.review("draft", eval_suite=suite)
plan = db.merge("draft", preview=True, eval_suite=suite)
```

Inspect [the staged comparison](branches.md#retrieval-gates). On approval, repeat the suite on apply with `if_head=plan["ours"]` and `if_source_head=plan["theirs"]`. WASM callers use inline JSONL input.
