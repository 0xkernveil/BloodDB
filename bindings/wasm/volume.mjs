// The six host operations only transfer bytes. The browser has no database
// parser and no access to the user's filesystem through this adapter.
const limit = 64 * 1024 * 1024;
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", {fatal: true});

export async function createBloodDB(module, initial = new Uint8Array()) {
  if (!(module instanceof WebAssembly.Module)) module = await WebAssembly.compile(module);
  if (!(initial instanceof Uint8Array) || initial.length > limit) throw new RangeError("Invalid image");
  let file = new Uint8Array(initial);
  let length = file.length;
  let input, consumed, chunks, outputSize, wasm, undo, originalLength;
  const memory = (ptr, n) => new Uint8Array(wasm.memory.buffer, ptr >>> 0, n >>> 0);
  const env = {
    bdb_size: () => length,
    bdb_random(ptr, n) {
      crypto.getRandomValues(memory(ptr, n));
    },
    bdb_read(at, ptr, n) {
      const bytes = file.subarray(at, Math.min(at + n, length));
      memory(ptr, bytes.length).set(bytes);
      return bytes.length;
    },
    bdb_write(at, ptr, n) {
      if (at < 0 || n < 0 || at + n > limit || at > length) return 0;
      if (at < originalLength) undo.push([at, file.slice(at, Math.min(originalLength, at + n))]);
      if (at + n > file.length) {
        const next = new Uint8Array(Math.min(limit, Math.max(at + n, file.length * 2, 16384)));
        next.set(file);
        file = next;
      }
      file.set(memory(ptr, n), at);
      length = Math.max(length, at + n);
      return n;
    },
    bdb_input(ptr, n) {
      const bytes = input.subarray(consumed, consumed + n);
      memory(ptr, bytes.length).set(bytes);
      consumed += bytes.length;
      return bytes.length;
    },
    bdb_output(ptr, n, diagnostic) {
      // A failure after a partial stream returns a single structured error.
      if (diagnostic) { chunks = []; outputSize = 0; }
      if (outputSize + n > limit) return 0;
      chunks.push(memory(ptr, n).slice());
      outputSize += n;
      return n;
    }
  };
  const names = WebAssembly.Module.imports(module);
  if (names.length !== Object.keys(env).length ||
      !names.every(x => x.module === "env" && x.kind === "function" && Object.hasOwn(env, x.name))) {
    throw new Error("Unexpected WebAssembly imports");
  }
  wasm = (await WebAssembly.instantiate(module, {env})).exports;
  wasm.__wasm_call_ctors?.();

  function execute(args, data = new Uint8Array()) {
    if (!Array.isArray(args) || !args.length || !args.every(x => typeof x === "string")) {
      throw new TypeError("Pass an array of command arguments");
    }
    // TextEncoder replaces unpaired surrogates, which would change a write.
    if (typeof data === "string" && /[\ud800-\udfff]/u.test(data)) throw new TypeError("Malformed Unicode input");
    input = typeof data === "string" ? encoder.encode(data) : data;
    if (!(input instanceof Uint8Array) || input.length > limit) throw new RangeError("Invalid input");
    const argv = encoder.encode(JSON.stringify([args[0], "/memory.bdb", ...args.slice(1)]));
    if (argv.length > limit / 2) throw new RangeError("Command too large");
    const ptr = wasm.blood_alloc(argv.length, 16) >>> 0;
    if (!ptr) throw new Error("Cannot allocate WebAssembly input");
    consumed = outputSize = 0;
    chunks = [];
    undo = [];
    originalLength = length;
    let complete = false;
    try {
      memory(ptr, argv.length).set(argv);
      const rc = wasm.blooddb_mem_exec(ptr, argv.length);
      const bytes = new Uint8Array(outputSize);
      let offset = 0;
      for (const chunk of chunks) {
        bytes.set(chunk, offset);
        offset += chunk.length;
      }
      if (rc) {
        const details = JSON.parse(decoder.decode(bytes)).error;
        throw Object.assign(new Error(details.message), {status: rc, ...details});
      }
      complete = true;
      return bytes;
    } finally {
      if (!complete) {
        for (const [pos, old] of undo.reverse()) file.set(old, pos);
        length = originalLength;
      }
      input = chunks = undo = undefined;
      wasm.blood_free(ptr, argv.length);
    }
  }

  return {
    execute,
    json(args, data) { return JSON.parse(decoder.decode(execute(args, data))); },
    rows(args, data) {
      const lines = decoder.decode(execute(args, data)).trim();
      return lines ? lines.split("\n").map(line => JSON.parse(line)) : [];
    },
    image() { return file.slice(0, length); },
    get size() { return length; }
  };
}
