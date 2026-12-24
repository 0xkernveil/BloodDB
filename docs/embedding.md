# Embedding BloodDB on macOS, Linux and the web

Both targets are built by [the binding script](../scripts/build-bindings.sh) from the same Blood storage and command sources as the native executable. They call the engine in-process. Each operation opens and closes one database, so batch small operations together. These interfaces are experimental.

## Native calls

```sh
make test-bindings
cc -std=c11 -Ibuild tests/embedded.c build/libblooddb.a -o build/client
```

`make bindings` produces `build/blooddb.h`, `build/libblooddb.a` and a shared library: `build/libblooddb.dylib` on macOS and `build/libblooddb.so` on Linux. The [C example](../tests/embedded.c) shows thread registration, error checking, snapshots, merge and binary data. The test links it both ways and independently opens its outputs with the CLI.

- Include the generated header. Register each calling thread with `blood_thread_enter()`, check the return value, and call `blood_thread_leave()` when done. After every call check `blood_last_trap_code()` before interpreting the result.
- `blooddb_exec` takes UTF-8 bytes for a JSON array of command arguments such as `["get","example.bdb","a","--raw"]`, an input byte slice for stdin, a `uint32_t` buffered flag (0 for Stable, 1 for buffered), and a caller-owned output byte slice. Use valid, non-overlapping buffers as the header specifies. Lengths exclude terminators. Avoid untrusted arguments, which can select native filesystem paths.
- The upper 32 bits of the result are the command exit code. The low 32 bits give output length in bytes. Zero status returns command output, otherwise a JSON diagnostic. If the result exceeds capacity the destination stays untouched. **The operation already ran.** Never retry a write solely to obtain a longer result. Use `--if-head` for conditional writes, `--atomic` when the entire batch must succeed and immutable views for repeatable reads.
- The native adapter captures output before copying it. Budget memory for results as well as storage. Use the CLI for large streaming exports. Native commands use the same cooperative nonblocking file locks as the CLI.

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
    db.put("task", b"\x00\xff")
    print(db.get("task", "--snapshot", "base"))
    assert db.get("task") == b"\x00\xff"
PY
```

`Database.execute` accepts raw stdin via `data=` and returns bytes. `result` decodes one JSON result. Set `capacity=` for larger responses. `put` maps a Python dict, string and bytes to JSON, text and bytes respectively. `get` returns exact payload bytes and can retry a large read. A concurrent writer may advance an unpinned view between calls. Branch and snapshot options are passed through to the engine.

## WebAssembly

`make wasm` uses Blood 0.0.19 with a wasm-capable clang and wasm-ld. The script detects Homebrew LLVM 22 and LLD 22 on Apple Silicon. On Linux, install clang 16+ and lld. `LLVM_PREFIX` defaults to `/opt/homebrew/opt/llvm@22` on macOS and `/usr` elsewhere. `BLOOD_WASM_LD` overrides wasm-ld; otherwise it is found on `PATH`. `make test-wasm` also needs Node with WebAssembly and Web Crypto (tested with Node 22).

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

## Offline playground

Open `build/playground.html` directly in Chrome. It contains the module, CSS, JavaScript and a synthetic example. All processing happens locally. Open file reads a copy. Save revision changes that copy. Save file downloads a database. Closing or resetting the page discards unsaved work. The console accepts a command without a database path. Quote JSON arguments using single quotes. The editor supports text, JSON and base64 for binary data. The lists page through 100 names at a time. Saving an unedited text value preserves a leading BOM and CRLF bytes. Edited text uses the textarea's normalized line endings. On Chrome with source-aware JSON parsing the console retains large integers and decimal spellings. Use `execute(["get", key, "--raw"])` to preserve original JSON bytes in JavaScript. `json` and `rows` decode numbers as standard JavaScript numbers. Use the CLI for large datasets and exact byte-oriented editing.

Optional browser acceptance uses a disposable Chrome profile, local files and no server.

```sh
npm --prefix "$PWD/build/qa" install --ignore-scripts --no-save --no-audit --no-fund playwright-core@1.65.1
make test-playground
```

[The check](../tests/playground.mjs) exercises the real embedded module, navigation, editing, read-only snapshots, branches, history, diff, HTML escaping, reset, download, independent native verification and reopen. It fails on page errors, non-local requests or horizontal page overflow. It writes screenshots to `build/qa/view-{1536,1366,390}.png`.

Local Chrome acceptance on 2026-12-23 used the following visual checks against the design study.

| Area | Observed result |
| --- | --- |
| Header | Black and red wordmark, divider and three file controls line up. The controls wrap on mobile. |
| Navigation | The branch selector, key selection and snapshots stay on the left at desktop widths. At 390 px they form horizontal rows above the editor. |
| Editor | Key, revision, line numbers and red and blue syntax colors match the sample. The editor retains its own scroll area. |
| Toolbar and console | The revision action and console command stay visible. The sample result also shows `priority` because the engine returns the complete document. |
| Footer | Green in-memory indicator and WebAssembly label remain visible at 1536×1024, 1366×768 and 390×844. |
