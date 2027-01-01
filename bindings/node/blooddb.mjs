// Synchronous operations after opening. Both drivers execute Blood commands.
// There is no JS database parser or automatic retry of any command.
import {spawnSync} from "node:child_process";
import {readFile} from "node:fs/promises";
import {resolve} from "node:path";
import {fileURLToPath} from "node:url";
import {createBloodDB} from "../wasm/volume.mjs";

const decoder = new TextDecoder("utf-8", {fatal: true});
const build = name => fileURLToPath(new URL("../../build/" + name, import.meta.url));

export class BloodDBError extends Error {
  constructor(status, details, options) {
    super(details.message, options);
    this.name = "BloodDBError";
    this.code = details.code;
    this.status = status;
    this.details = details;
  }
}

function encode(value) {
  return JSON.stringify(value, (_key, item) => {
    if (typeof item === "number" && !Number.isFinite(item)) throw new TypeError("Expected finite numbers");
    if (["undefined", "function", "symbol", "bigint"].includes(typeof item)) {
      throw new TypeError("Expected a JSON value");
    }
    return item;
  });
}

function string(value) {
  if (typeof value !== "string" || value.includes("\0") || !value.isWellFormed()) {
    throw new TypeError("Expected a well-formed string without NUL");
  }
  return value;
}

function integer(value, minimum = 0) {
  if (!Number.isSafeInteger(value) || value < minimum) {
    throw new RangeError(`Expected a safe integer >= ${minimum}`);
  }
  return String(value);
}

function listed(values, width) {
  if (!Array.isArray(values) || !values.length || values.length > 256) {
    throw new TypeError("Expected an array of 1 to 256 strings");
  }
  for (const value of values) {
    if (!string(value) || value.includes(",") || Buffer.byteLength(value) > width) {
      throw new TypeError(`Expected a nonempty string without commas up to ${width} bytes`);
    }
  }
  return values.join(",");
}

function record(value) {
  if (!value || typeof value !== "object" || Array.isArray(value) ||
      ![null, Object.prototype].includes(Object.getPrototypeOf(value))) {
    throw new TypeError("Expected a plain object");
  }
  return value;
}

const view = ["branch", "snapshot", "commit"];
const retrieval = [...view, "at", "rev", "prefix", "limit", "where", "explain"];
const write = ["branch", "ifHead"];
const gateRules = {
  assertions: ["--assert", 4096], uniqueRelations: ["--unique-relation", 256],
  disjointRelations: ["--disjoint-relations", 513], atomicPrefixes: ["--atomic-prefix", 256]
};
const mergeFlags = ["jsonFields", "only", "exclude", "noDanglingEdges", ...Object.keys(gateRules)];
const switches = ["noDanglingEdges", "explain", "failOnRegression", "dryRun", "jsonFields", "values", "incoming", "memory"];
function flags(options, allowed) {
  const keys = Object.keys(record(options));
  if (keys.filter(k => view.includes(k) || k === "at" || (k === "rev" && allowed.includes("at"))).length > 1) {
    throw new TypeError("Select one read view");
  }
  if (keys.includes("only") && keys.includes("exclude")) throw new TypeError("Choose only or exclude");
  const result = [];
  for (const key of keys) {
    if (!allowed.includes(key)) throw new TypeError("Unknown option " + key);
    const flag = "--" + key.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
    const value = options[key];
    if (Object.hasOwn(gateRules, key)) {
      const [option, width] = gateRules[key];
      const rules = typeof value === "string" ? [value] : value;
      if (!Array.isArray(rules) || !rules.length || rules.length > 16) throw new TypeError("Expected 1 to 16 rules");
      for (const rule of rules) {
        if (!string(rule) || Buffer.byteLength(rule) > width) throw new TypeError("Invalid rule length");
        result.push(option + "=" + rule);
      }
    } else if (key === "overlapThreshold") {
      if (!Number.isFinite(value) || value <= 0 || value > 1) throw new RangeError("Expected a threshold in (0, 1]");
      result.push(flag, String(value));
    } else if (key === "where") {
      const predicates = typeof value === "string" ? [value] : value;
      if (!Array.isArray(predicates) || !predicates.length || predicates.length > 16) {
        throw new TypeError("Expected 1 to 16 predicates");
      }
      for (const predicate of predicates) {
        if (!string(predicate) || Buffer.byteLength(predicate) > 4096) throw new TypeError("Invalid predicate length");
        result.push(flag, predicate);
      }
    } else if (["only", "exclude", "protect"].includes(key)) {
      if (!Array.isArray(value) || !value.length) throw new TypeError("Expected a non-empty array");
      for (const id of value) {
        if (!string(id)) throw new TypeError("Empty ID");
        if (key === "protect") result.push(flag, id);
        else result.push(flag + "=" + id);
      }
    } else if (["k", "top", "maxSteps", "hops", "maxNodes", "maxEdges"].includes(key)) {
      result.push(flag, integer(value, 1));
    } else if (switches.includes(key)) {
      if (typeof value !== "boolean") throw new TypeError("Expected a boolean for " + key);
      if (value) result.push(flag);
    } else if (["since", "ifHead", "ifSource", "commit", "base", "limit", "rev", "at"].includes(key)) {
      result.push(flag, integer(value, key === "limit" || key === "rev" || key === "at" ? 1 : 0));
    } else {
      result.push(flag, string(value));
    }
  }
  return result;
}

function embedding(values) {
  if (values instanceof Uint8Array) return ["--f32le", values];
  if (!Array.isArray(values) && !(values instanceof Float32Array)) {
    throw new TypeError("Expected a numeric vector or packed little-endian bytes");
  }
  return ["--stdin", encode(Array.from(values))];
}

function database(backend, invoke) {
  const execute = (args, data = new Uint8Array()) => {
    if (!Array.isArray(args) || !args.length || !/^(?:[a-z]+|get-many|search-diff|bundle-(?:create|inspect|apply))$/.test(string(args[0]))) {
      throw new TypeError("Expected a BloodDB command without a database path");
    }
    for (const arg of args) string(arg);
    if (!(data instanceof Uint8Array) && typeof data !== "string") {
      throw new TypeError("Expected a string or byte input");
    }
    if (typeof data === "string" && !data.isWellFormed()) throw new TypeError("Malformed Unicode input");
    try {
      return invoke(args, data);
    } catch (error) {
      if (error instanceof BloodDBError || !error.status || !error.code) throw error;
      const {status, code, message, ...details} = error;
      throw new BloodDBError(status, {code, message, ...details}, {cause: error});
    }
  };
  const json = (args, data) => JSON.parse(decoder.decode(execute(args, data)));
  const rows = (args, data) => decoder.decode(execute(args, data)).split("\n").filter(Boolean).map(row => JSON.parse(row));

  function gated(args, options, allowed) {
    const {evalSuite, ...rest} = record(options);
    args.push(...flags(rest, allowed));
    if (evalSuite === undefined) return json(args);
    if (!Array.isArray(evalSuite) || !evalSuite.length || evalSuite.length > 256)
      throw new TypeError("Expected 1 to 256 evaluation queries");
    return json([...args, "--eval-suite", "-"], Array.from(evalSuite, q => encode(record(q))).join("\n"));
  }

  function ranked(op, query, options) {
    const {text, vector, vectorId, ...extra} = record(query);
    if (Object.keys(extra).length || (op !== "context" && vectorId !== undefined)) {
      throw new TypeError("Unknown search field");
    }
    const args = [op, ...options];
    if (text !== undefined) args.push("--text", string(text));
    else if (op !== "context" || (vector === undefined && vectorId === undefined)) {
      throw new TypeError("Missing query");
    }
    if (vectorId !== undefined) {
      if (vector !== undefined) throw new TypeError("Choose vector or vectorId");
      args.push("--id", string(vectorId));
    }
    if (vector === undefined) return json(args);
    const [mode, data] = embedding(vector);
    return json([...args, "--vector", mode], data);
  }

  return {
    backend, execute, json, rows,
    init(options = {}) { return json(["init", ...flags(options, ["memory"])]); },
    status() { return json(["status"]); },
    verify() { return json(["verify"]); },
    snapshot(name) { return json(["snapshot", "create", name]); },
    snapshots() { return json(["snapshot", "list"]).snapshots; },
    branch(name, options = {}) {
      if (Object.hasOwn(options, "from") && Object.hasOwn(options, "snapshot")) {
        throw new TypeError("Choose from or snapshot");
      }
      return json(["branch", "create", name, ...flags(options, ["from", "snapshot"])]);
    },
    branches() { return json(["branch", "list"]).branches; },
    dropBranch(name) { return json(["branch", "drop", name]); },
    put(id, value, options = {}) {
      const kind = value instanceof Uint8Array ? "bytes" : typeof value === "string" ? "text" : "json";
      const data = kind === "json" ? encode(record(value)) : value;
      return json(["put", id, "--type", kind, "--stdin", ...flags(options, write)], data);
    },
    get(id, options = {}) { return json(["get", id, ...flags(options, [...view, "rev"])]); },
    getMany(keys, options) {
      const {branches, branchesPrefix, ...extra} = record(options);
      const explicit = Object.hasOwn(options, "branches");
      if (explicit === Object.hasOwn(options, "branchesPrefix")) {
        throw new TypeError("Choose exactly one of branches and branchesPrefix");
      }
      const selector = explicit ? ["--branches", listed(branches, 96)] : ["--branches-prefix", string(branchesPrefix)];
      if (!explicit && Buffer.byteLength(branchesPrefix) > 96) throw new RangeError("Prefix exceeds 96 bytes");
      return rows(["get-many", ...selector, "--keys", listed(keys, 256), ...flags(extra, ["limit"])]);
    },
    getRaw(id, options = {}) { return execute(["get", id, "--raw", ...flags(options, [...view, "rev"])]); },
    blame(id, options = {}) { return json(["blame", id, ...flags(options, [...view, "rev"])]); },
    history(id, options = {}) { return json(["history", id, ...flags(options, view)]).revisions; },
    delete(id, options = {}) { return json(["delete", id, ...flags(options, write)]); },
    restore(id, rev, options = {}) {
      return json(["restore", id, "--rev", integer(rev, 1), ...flags(options, write)]);
    },
    batchAtomic(edits, options = {}) {
      if (!Array.isArray(edits) || edits.length === 0) throw new TypeError("Expected a non-empty edit array");
      const data = Array.from(edits, edit => encode(record(edit))).join("\n");
      return rows(["batch", "--atomic", ...flags(options, write)], data);
    },
    bundleCreate(source, options = {}) {
      const {base = "@", ...extra} = record(options);
      return execute(["bundle-create", string(source), "--base", string(base), ...flags(extra, [])]);
    },
    bundleInspect(bundle) { return json(["bundle-inspect"], bundle); },
    bundleApply(bundle, options = {}) {
      return json(["bundle-apply", ...flags(options, [...write, "createBranch", "dryRun"])], bundle);
    },
    changes(options = {}) {
      return rows(["changes", ...flags(options, ["branch", "since", "prefix", "limit"])]);
    },
    diff(from, to, options = {}) {
      if (string(from).startsWith("--") || string(to).startsWith("--")) {
        throw new TypeError("Use branch:NAME for a branch starting with --");
      }
      return json(["diff", from, to, ...flags(options, ["values", "prefix"])]);
    },
    review(source, options = {}) {
      return gated(["review", source], options, ["into", "protect", "overlapThreshold", ...mergeFlags]);
    },
    searchDiff(from, to, query, options = {}) {
      return ranked("search-diff", query, ["--from", from, "--to", to, ...flags(options, ["limit", "prefix", "where"])]);
    },
    bisect(query, options) {
      const {from, to, ...extra} = record(options);
      const args = flags(extra, ["branch", "prefix", "where", "maxSteps", "top", "expect"]);
      if (from !== undefined) args.push("--from", integer(from, 1));
      if (to !== undefined) args.push("--to", integer(to, 1));
      return ranked("bisect", query, args);
    },
    eval(queries, options) {
      const {compare, ...extra} = record(options);
      if (!Array.isArray(compare) || compare.length !== 2 || !Array.isArray(queries) ||
          queries.length < 1 || queries.length > 256) throw new TypeError("Expected two views and 1 to 256 queries");
      const data = Array.from(queries, q => encode(record(q))).join("\n");
      return json(["eval", "--suite-stdin", "--compare", ...compare,
        ...flags(extra, ["prefix", "where", "k", "failOnRegression"])], data);
    },
    previewMerge(source, options = {}) {
      return gated(["merge", source, "--dry-run"], options, ["branch", "base", ...mergeFlags]);
    },
    merge(source, options = {}) {
      if (!Object.keys(options).includes("ifHead") || !Object.keys(options).includes("ifSource")) {
        throw new TypeError("Pass ifHead and ifSource from previewMerge");
      }
      return gated(["merge", source], options, [...write, "ifSource", "base", ...mergeFlags]);
    },
    putVector(id, values, options = {}) {
      const [mode, data] = embedding(values);
      return json(["vector", "put", id, mode, ...flags(options, write)], data);
    },
    search(query, options = {}) {
      if (query && Object.hasOwn(query, "text")) {
        return ranked("search", query, flags(options, retrieval));
      }
      const [mode, data] = typeof query === "string" ? ["--id", undefined] : embedding(query);
      const selection = mode === "--id" ? [mode, query] : [mode];
      return json(["vector", "search", ...selection, ...flags(options, retrieval)], data);
    },
    context(query, options = {}) {
      return ranked("context", query, flags(options, [...retrieval, "hops", "direction", "relation", "maxNodes", "maxEdges"]));
    },
    putEdge(from, relation, to, doc = {}, options = {}) {
      return json(["edge", "add", from, relation, to, encode(record(doc)), ...flags(options, write)]);
    },
    edges(id, options = {}) {
      return rows(["edge", "list", id, ...flags(options, [...view, "relation", "incoming"])]);
    }
  };
}

/** Adapt an existing volume without copying its image or opening a file. */
export function fromVolume(volume) {
  return {...database("wasm", (args, data) => volume.execute(args, data)), image: () => volume.image()};
}

/** Omit module to use this checkout's build/blooddb.wasm. */
export async function openWasm({module, image} = {}) {
  const binary = module ?? await readFile(build("blooddb.wasm"));
  return fromVolume(await createBloodDB(binary, image));
}

/** The caller must trust both the executable and any low-level command arguments. */
export function openCli(path, {binary = build("blooddb"), timeoutMs = 60000, maxBuffer = 64 * 1024 ** 2, lockTimeoutMs = 0} = {}) {
  if (!string(path) || !string(binary)) throw new TypeError("Expected non-empty local paths");
  const executable = resolve(binary);
  const file = resolve(path);
  integer(timeoutMs, 1);
  integer(maxBuffer, 1);
  integer(lockTimeoutMs, 0);
  if (lockTimeoutMs > 60000) throw new RangeError("Expected a safe integer between 0 and 60000");
  const diagnosticHeadroom = 64 * 1024;
  const lockFlags = lockTimeoutMs ? ["--lock-timeout-ms", String(lockTimeoutMs)] : [];
  return database("cli", ([op, ...args], input) => {
    const proc = spawnSync(executable, [...lockFlags, op, file, ...args], {
      input,
      timeout: timeoutMs,
      maxBuffer: maxBuffer + diagnosticHeadroom,
      shell: false
    });
    // A guard may exit before reading a large stdin payload, causing EPIPE.
    if (proc.status > 0 && !proc.signal && (!proc.error || proc.error.code === "EPIPE")) {
      let diagnostic;
      try { diagnostic = JSON.parse(decoder.decode(proc.stderr)).error; } catch { /* invalid diagnostic */ }
      if (typeof diagnostic?.code === "string" && diagnostic.code && typeof diagnostic.message === "string") {
        throw new BloodDBError(proc.status, diagnostic);
      }
    }
    if (proc.error || proc.signal) {
      throw new BloodDBError(proc.status, {
        code: proc.error?.code || "ERR_SIGNAL",
        message: "CLI did not complete normally. Inspect database state before retrying a write."
      }, {cause: proc.error});
    }
    if (proc.status !== 0) {
      throw new BloodDBError(proc.status, {code: "ERR_CLI", message: "Invalid CLI diagnostic"});
    }
    if (proc.stdout.byteLength > maxBuffer) {
      throw new BloodDBError(null, {
        code: "ENOBUFS",
        message: "CLI output exceeded maxBuffer."
      });
    }
    return new Uint8Array(proc.stdout.buffer, proc.stdout.byteOffset, proc.stdout.byteLength);
  });
}
