"""MCP tool definitions and their closed mapping to BloodDB commands."""
import base64
import binascii
from decimal import Decimal, InvalidOperation
import json
import re


class NegativeZero(int):
    """Keep JSON -0 distinct from 0, including in integer arguments."""


class NumberToken:
    """A validated fraction or exponent supplied only by the JSON decoder."""

    __slots__ = ("token",)

    def __init__(self, token):
        self.token = token


_json = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def encode(value):
    # The standard encoder would round decimals. Only decoder tokens bypass
    # its scalar escaping, including on the way back in structuredContent.
    if isinstance(value, NumberToken):
        return value.token
    if isinstance(value, NegativeZero):
        return "-0"
    if isinstance(value, dict):
        return "{" + ",".join(_json.encode(k) + ":" + encode(v) for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(encode, value)) + "]"
    return _json.encode(value)


def obj(properties, *required):
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


STRING = {"type": "string"}
BOOL = {"type": "boolean"}
DOC = {"type": "object"}
MAX_ID = 256  # UTF-8 bytes, shared with the engine
ID = {"type": "string", "minLength": 1, "maxLength": MAX_ID, "pattern": r"^[^\u0000\r\n]+$"}
NAME = {**ID, "maxLength": 96, "pattern": r"^[^\u0000\r\n:]+$"}
HEAD = {"type": "integer", "minimum": 0, "maximum": 2**53 - 1}
REV = {**HEAD, "minimum": 1}
VECTOR = {"type": "array", "items": {"type": "number"}, "minItems": 1, "maxItems": 16384}
VIEW = {"branch": NAME, "snapshot": NAME, "commit": HEAD}
WRITE = {"branch": NAME, "if_head": HEAD}
VALUE = {"doc": DOC, "text": STRING, "base64": {"type": "string", "contentEncoding": "base64"}}
EDGE = {"from": ID, "relation": ID, "to": ID}
ENDPOINT = {**ID, "description": "Branch, branch:NAME, snapshot:NAME, commit:N or @ (active)."}
PREFIX = {**STRING, "maxLength": MAX_ID, "pattern": r"^[^\u0000\r\n]*$"}
POINT_LIST = {"type": "array", "minItems": 1, "maxItems": 256, "uniqueItems": True}
K = {**REV, "maximum": 1024}
TEXT = {**STRING, "minLength": 1, "maxLength": 16384, "pattern": r"^[^\u0000]+$"}
PREDICATE = {**TEXT, "maxLength": 4096}
WHERE = {"oneOf": [PREDICATE, {"type": "array", "minItems": 1, "maxItems": 16, "items": PREDICATE}],
         "description": "AND predicates on live JSON documents, e.g. team=red, meta.rank>=2, tags~=guide, owner?"}
RETRIEVAL = {"limit": K, "prefix": PREFIX, "at": REV, "rev": REV, "where": WHERE, "explain": BOOL, **VIEW}
SELECTOR = {**STRING, "pattern": r"^(?:(?:branch|snapshot):[^\u0000\r\n:]{1,96}|rev:[0-9]+)$"}
IDS = {**POINT_LIST, "items": ID}
GATE_RULES = {"assertions": ("assert", PREDICATE), "atomic_prefixes": ("atomic-prefix", ID),
              "unique_relations": ("unique-relation", ID),
              "disjoint_relations": ("disjoint-relations", {**ID, "maxLength": 513})}
GATES = {"json_fields": BOOL, "only": IDS, "exclude": IDS, "no_dangling_edges": BOOL,
         **{key: {"oneOf": [item, {"type": "array", "minItems": 1, "maxItems": 16, "items": item}]}
            for key, (_, item) in GATE_RULES.items()}}
QUERY = obj({"id": ID, "text": TEXT, "vector": VECTOR, "relevant": {**IDS, "maxItems": 1024},
             "k": K}, "id", "text", "relevant")
GATES["eval_suite"] = {"type": "array", "minItems": 1, "maxItems": 256, "items": QUERY}
POINT_KEYS = {**POINT_LIST, "items": {**ID, "pattern": r"^[^\u0000\r\n,]+$"}}
POINT_BRANCHES = {**POINT_LIST, "items": {**NAME, "pattern": r"^[^\u0000\r\n:,]+$"}}
BRANCH_PREFIX = {**STRING, "maxLength": 96, "pattern": r"^[^\u0000\r\n:]*$"}


def edit(op, fields, *required):
    return obj({"op": {"type": "string", "const": op}, **fields}, "op", *required)


EDITS = {
    "put": edit("put", {"id": ID, **VALUE}, "id"),
    "delete": edit("delete", {"id": ID}, "id"),
    "restore": edit("restore", {"id": ID, "rev": REV}, "id", "rev"),
    "vector": {**edit("vector", {"id": ID, "vector": VECTOR, "base64": VALUE["base64"]}, "id"),
               "oneOf": [{"properties": {key: {}}, "required": [key]} for key in ("vector", "base64")]},
    "unvector": edit("unvector", {"id": ID}, "id"),
    "edge": edit("edge", {**EDGE, "doc": DOC}, *EDGE),
    "unedge": edit("unedge", EDGE, *EDGE),
}
BATCH = {"type": "array", "items": {"oneOf": list(EDITS.values())},
         "minItems": 1, "maxItems": 1024}


def catalog(pinned):
    tools = {}
    db = {**STRING, "minLength": 1, "description": (
        "Optional name of the pinned .bdb file." if pinned else
        "A .bdb filename in the configured directory. No subdirectories.")}

    def add(name, description, fields, *required, read=False, exclusive=()):
        name = "blooddb_" + name
        schema = obj({"db": db, **fields}, *required)
        if not pinned:
            schema["required"].append("db")
        if exclusive:
            # Strict schema compilers require a local declaration for each
            # required property. The parent still validates its full shape.
            schema["oneOf"] = [{"properties": {key: {}}, "required": [key]} for key in exclusive]
        tools[name] = {"name": name, "description": description, "inputSchema": schema,
                       "annotations": {"readOnlyHint": read, "openWorldHint": False,
                                       "destructiveHint": not read}}

    add("init", "Create a new format 2 file. Set memory for vectors and edges.", {"memory": BOOL})
    add("status", "Read the active branch, commit and revision counters.", {}, read=True)
    add("snapshot_create", "Pin the active branch's current view.", {"name": NAME}, "name")
    add("branch_create", "Fork the active view, a snapshot or another branch (from).",
        {"name": NAME, "snapshot": NAME, "from": NAME}, "name")
    add("branch_list", "List branch heads and the active branch.", {}, read=True)
    add("branch_delete", "Drop an inactive branch name. Its old commits remain.", {"name": NAME}, "name")
    add("put", "Append one value. Supply exactly one of doc, text or base64.",
        {"id": ID, **VALUE, **WRITE}, "id")
    add("get", "Read a key, optionally at rev. Select at most one branch, snapshot or commit.",
        {"id": ID, "rev": REV, **VIEW}, "id", read=True)
    add("get_many", "Read keys across branches in list order or by branches_prefix in byte order. "
        "Returns rows including misses. Limit counts all rows.",
        {"keys": POINT_KEYS, "branches": POINT_BRANCHES, "branches_prefix": BRANCH_PREFIX,
         "limit": {**REV, "maximum": 65536}}, "keys", read=True, exclusive=("branches", "branches_prefix"))
    add("blame", "Trace current top-level JSON fields on the first-parent history. "
        "Check truncated and nullable commit IDs after retention.", {"id": ID, "rev": REV, **VIEW}, "id", read=True)
    add("history", "List a key's first-parent revisions, oldest first, in one view.",
        {"id": ID, **VIEW}, "id", read=True)
    add("delete", "Append a tombstone. History remains.", {"id": ID, **WRITE}, "id")
    add("batch_atomic", "Publish all edits or none. Each put needs exactly one of doc, text, base64.",
        {"edits": BATCH, **WRITE}, "edits")
    blob = {**VALUE["base64"], "maxLength": 2000000}
    add("bundle_create", "Export a branch delta as base64 (up to 1500000 bytes).",
        {"source": NAME, "base": ENDPOINT}, "source", read=True)
    add("bundle_inspect", "Verify and summarize inline bundle bytes.", {"bundle": blob}, "bundle", read=True)
    add("bundle_apply", "Apply an inline bundle to the matching base.",
        {"bundle": blob, "create_branch": NAME, "dry_run": BOOL, **WRITE}, "bundle")
    add("changes", "Read first-parent mutations and a resume cursor. Limit counts whole commits.",
        {"branch": NAME, "since": HEAD, "prefix": PREFIX, "limit": K}, read=True)
    add("diff", "Compare two views. From defaults to the active branch. Values are opt-in.",
        {"from": ENDPOINT, "to": ENDPOINT, "prefix": PREFIX, "values": BOOL}, "to", read=True)
    add("merge", "Preview with dry_run=true. To apply, pass preview.ours as if_head and "
        "preview.theirs as if_source. json_fields combines independent top-level changes.",
        {"source": NAME, "dry_run": BOOL, "if_source": HEAD, **GATES, **WRITE}, "source")
    add("review", "Review the source relative to the merge base. Check assertions and graph rules. Overlaps warn only.",
        {"source": NAME, "into": NAME, "protect": IDS, **GATES,
         "overlap_threshold": {"type": "number", "exclusiveMinimum": 0, "maximum": 1}}, "source", read=True)
    add("search_diff", "Compare top hits between branch:NAME, snapshot:NAME or rev:N views.",
        {"from": SELECTOR, "to": SELECTOR, "text": TEXT, "vector": VECTOR,
         "limit": K, "prefix": PREFIX, "where": WHERE}, "from", "to", "text", read=True)
    add("bisect", "Scan first-parent history for regressions and recoveries in the top K.",
        {"text": TEXT, "vector": VECTOR, "expect": ID, "top": K, "branch": NAME,
         "from": REV, "to": REV, "prefix": PREFIX, "where": WHERE, "max_steps": K}, "text", "expect", "top", read=True)
    add("eval", "Compare retrieval metrics on an inline query suite across two views.",
        {"queries": {"type": "array", "minItems": 1, "maxItems": 256, "items": QUERY},
         "compare": {"type": "array", "minItems": 2, "maxItems": 2, "items": SELECTOR},
         "k": K, "prefix": PREFIX, "where": WHERE, "fail_on_regression": BOOL}, "queries", "compare", read=True)
    add("restore", "Append the value visible at rev on the destination branch.",
        {"id": ID, "rev": REV, **WRITE}, "id", "rev")
    add("vector_put", "Store a nonzero f32 embedding in a memory-enabled database.",
        {"id": ID, "vector": VECTOR, **WRITE}, "id", "vector")
    add("search", "BM25 over text and JSON strings, optionally fused with exact cosine via RRF.",
        {"text": TEXT, "vector": VECTOR, **RETRIEVAL}, "text", read=True)
    add("vector_search", "Exact cosine search by coordinates or stored vector ID in one view.",
        {"query": {"oneOf": [ID, VECTOR]}, **RETRIEVAL}, "query", read=True)
    add("context", "Rank seeds using text, vector or vector_id and expand a versioned graph in one read. "
        "Filters constrain every node. The node budget includes seeds.",
        {"text": TEXT, "vector": VECTOR, "vector_id": ID, "relation": ID,
         "direction": {**STRING, "pattern": "^(out|in|both)$"}, "hops": {**REV, "maximum": 8},
         "max_nodes": K, "max_edges": {**REV, "maximum": 4096}, **RETRIEVAL}, read=True)
    context = tools["blooddb_context"]["inputSchema"]
    context["anyOf"] = [{"properties": {key: {}}, "required": [key]} for key in ("text", "vector", "vector_id")]
    context["not"] = {"properties": {"vector": {}, "vector_id": {}}, "required": ["vector", "vector_id"]}
    add("edge_put", "Create or replace a directed edge with optional JSON properties.",
        {**EDGE, "doc": DOC, **WRITE}, *EDGE)
    add("edge_list", "List outgoing or incoming links for an ID in one view.",
        {"id": ID, "incoming": BOOL, "relation": ID, **VIEW}, "id", read=True)
    add("verify", "Replay and verify the file without modifying it.", {}, read=True)
    return tools


class InvalidInput(ValueError):
    pass


def _parse_decimal(value):
    raw = encode(value)
    if len(raw) > 128:
        raise InvalidInput("number exceeds 128 characters")
    try:
        dec = Decimal(raw)
    except InvalidOperation as exc:
        raise InvalidInput("invalid number") from exc
    if not dec.is_finite():
        raise InvalidInput("non-finite number")
    return dec


def _check_number_bounds(value, schema, at):
    if not any(k in schema for k in ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum")):
        return
    dec = _parse_decimal(value)
    if "minimum" in schema and dec < Decimal(str(schema["minimum"])):
        raise InvalidInput(f"{at}: number out of range")
    if "exclusiveMinimum" in schema and dec <= Decimal(str(schema["exclusiveMinimum"])):
        raise InvalidInput(f"{at}: number out of range")
    if "maximum" in schema and dec > Decimal(str(schema["maximum"])):
        raise InvalidInput(f"{at}: number out of range")
    if "exclusiveMaximum" in schema and dec >= Decimal(str(schema["exclusiveMaximum"])):
        raise InvalidInput(f"{at}: number out of range")


def validate(value, schema, at="arguments"):
    """Check the small JSON Schema subset used by the catalog, including nested edits."""
    if "oneOf" in schema and "properties" not in schema:
        choices = schema["oneOf"]
        if choices[0]["type"] == "object":
            op = value.get("op") if isinstance(value, dict) else None
            if not isinstance(op, str) or op not in EDITS:
                raise InvalidInput(f"{at}: expected an edit with a supported op")
            return validate(value, EDITS[op], at)
        # Stored ID or coordinates, and single predicate or predicate list.
        return validate(value, choices[0] if isinstance(value, str) else choices[1], at)

    kind = schema["type"]
    types = {"object": (dict,), "array": (list,), "number": (int, NegativeZero, NumberToken),
             "integer": (int, NegativeZero), "string": (str,), "boolean": (bool,)}
    if type(value) not in types[kind]:
        raise InvalidInput(f"{at}: expected {kind}")
    if kind == "object" and "properties" in schema:
        properties = schema["properties"]
        if "anyOf" in schema and not any(set(choice["required"]) <= value.keys() for choice in schema["anyOf"]):
            raise InvalidInput(f"{at}: supply text, vector or vector_id")
        if "not" in schema and set(schema["not"]["required"]) <= value.keys():
            raise InvalidInput(f"{at}: choose vector or vector_id")
        if "oneOf" in schema:
            choices = [option["required"][0] for option in schema["oneOf"]]
            if len(value.keys() & set(choices)) != 1:
                raise InvalidInput(f"{at}: choose exactly one of {', '.join(choices)}")
        if "base64" in properties and "doc" in properties and len(value.keys() & VALUE.keys()) != 1:
            raise InvalidInput(f"{at}: choose exactly one of doc, text or base64")
        for field in schema["required"]:
            if field not in value:
                raise InvalidInput(f"{at}: missing {field}")
        for field, part in value.items():
            if field not in properties:
                raise InvalidInput(f"{at}: unexpected property {field[:64]!r}")
            validate(part, properties[field], f"{at}.{field}")
    elif kind == "array":
        if not schema["minItems"] <= len(value) <= schema["maxItems"]:
            raise InvalidInput(f"{at}: expected {schema['minItems']} to {schema['maxItems']} items")
        for index, part in enumerate(value):
            validate(part, schema["items"], f"{at}[{index}]")
        if schema.get("uniqueItems") and len(set(value)) != len(value):
            raise InvalidInput(f"{at}: repeated item")
    elif kind == "string":
        if (len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", len(value))
                or (schema == PREFIX and len(value.encode("utf-8")) > MAX_ID)
                or ("pattern" in schema and not re.fullmatch(schema["pattern"], value))):
            raise InvalidInput(f"{at}: invalid string or length")
        if schema.get("contentEncoding") == "base64":
            try:
                base64.b64decode(value, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise InvalidInput(f"{at}: invalid base64") from exc
    elif kind == "integer" and not schema["minimum"] <= value <= schema["maximum"]:
        raise InvalidInput(f"{at}: integer out of range")
    elif kind == "number":
        _check_number_bounds(value, schema, at)


def command(name, args):
    """Return one argv (without DB), stdin and an optional JSONL result key."""
    op = name.removeprefix("blooddb_")
    data = b""
    rows = None
    selectors = VIEW.keys() | {"at"}
    if op in ("search", "vector_search", "context"):
        selectors.add("rev")
    if len(args.keys() & selectors) > 1:
        raise InvalidInput("Choose a single read view")
    if op == "branch_create" and "from" in args and "snapshot" in args:
        raise InvalidInput("Choose from or snapshot")
    if op in ("status", "verify", "init"):
        argv = [op]
    elif op in ("get", "delete", "restore", "history", "blame"):
        argv = [op, args["id"]]
    elif op == "get_many":
        # JSON Schema maxLength counts characters. The engine bounds UTF-8 bytes.
        if any(len(key.encode()) > 256 for key in args["keys"]):
            raise InvalidInput("Key exceeds 256 UTF-8 bytes")
        if "branches" in args:
            names = args["branches"]
            selection = ["--branches", ",".join(names)]
        else:
            names = [args["branches_prefix"]]
            selection = ["--branches-prefix", args["branches_prefix"]]
        if any(len(name.encode()) > 96 for name in names):
            raise InvalidInput("Branch name or prefix exceeds 96 UTF-8 bytes")
        argv, rows = ["get-many", *selection, "--keys", ",".join(args["keys"])], "rows"
    elif op == "put":
        field = next(key for key in VALUE if key in args)
        kind = {"doc": "json", "text": "text", "base64": "bytes"}[field]
        if field == "base64":
            data = base64.b64decode(args[field], validate=True)
        else:
            data = (encode(args[field]) if field == "doc" else args[field]).encode()
        argv = ["put", args["id"], "--type", kind, "--stdin"]
    elif op == "snapshot_create":
        argv = ["snapshot", "create", args["name"]]
    elif op == "branch_create":
        argv = ["branch", "create", args["name"]]
        if "from" in args:
            argv += ["--from", args["from"]]
    elif op == "branch_list":
        argv = ["branch", "list"]
    elif op == "branch_delete":
        argv = ["branch", "drop", args["name"]]
    elif op == "batch_atomic":
        argv, rows = ["batch", "--atomic"], "rows"
        data = "\n".join(map(encode, args["edits"])).encode()
    elif op == "bundle_create":
        argv = ["bundle-create", args["source"], "--base", args.get("base", "@"), "--encoded"]
    elif op in ("bundle_inspect", "bundle_apply"):
        argv = [op.replace("_", "-")]
        data = base64.b64decode(args["bundle"], validate=True)
        if "create_branch" in args:
            argv += ["--create-branch", args["create_branch"]]
    elif op == "changes":
        argv, rows = ["changes", "--since", str(args.get("since", 0))], "rows"
    elif op == "diff":
        argv = ["diff", args.get("from", "@"), args["to"]]
        if any(s.startswith("--") for s in argv[1:]):
            raise InvalidInput("Use branch:NAME for a branch starting with --")
    elif op == "review":
        argv = ["review", args["source"]]
        if "into" in args:
            argv += ["--into", args["into"]]
        for prefix in args.get("protect", []):
            argv += ["--protect", prefix]
    elif op == "eval":
        argv = ["eval", "--suite-stdin", "--compare", *args["compare"]]
        data = "\n".join(map(encode, args["queries"])).encode()
        if "k" in args:
            argv += ["--k", str(args["k"])]
        if args.get("fail_on_regression"):
            argv.append("--fail-on-regression")
    elif op == "merge":
        if not args.get("dry_run") and not {"if_head", "if_source"} <= args.keys():
            raise InvalidInput("Preview with dry_run=true, then supply if_head and if_source")
        argv = ["merge", args["source"]]
    elif op == "vector_put":
        argv = ["vector", "put", args["id"], "--stdin"]
        data = encode(args["vector"]).encode()
    elif op in ("search", "search_diff", "bisect", "context"):
        argv = [op.replace("_", "-")]
        if "text" in args:
            argv += ["--text", args["text"]]
        if "vector_id" in args:
            argv += ["--id", args["vector_id"]]
        for key in ("from", "to", "expect", "top", "max_steps", "hops", "direction", "relation", "max_nodes", "max_edges"):
            if key in args:
                argv += ["--" + key.replace("_", "-"), str(args[key])]
        if "vector" in args:
            argv += ["--vector", "--stdin"]
            data = encode(args["vector"]).encode()
    elif op == "vector_search":
        query = args["query"]
        argv = ["vector", "search"]
        if isinstance(query, str):
            argv += ["--id", query]
        else:
            argv += ["--stdin"]
            data = encode(query).encode()
    elif op == "edge_put":
        argv = ["edge", "add", args["from"], args["relation"], args["to"]]
        if "doc" in args:
            props = encode(args["doc"])
            if len(props.encode()) > 65536:
                raise InvalidInput("For edge properties over 64 KiB use batch_atomic")
            argv.append(props)
    elif op == "edge_list":
        argv, rows = ["edge", "list", args["id"]], "edges"
        if "relation" in args:
            argv += ["--relation", args["relation"]]
    else:
        raise InvalidInput("Unsupported operation")
    for key in ("rev", "at", "branch", "snapshot", "commit", "if_head", "if_source", "prefix", "limit"):
        if key in args:
            argv += ["--" + key.replace("_", "-"), str(args[key])]
    if op in ("merge", "review"):
        if "eval_suite" in args:
            argv += ["--eval-suite", "-"]
            data = "\n".join(map(encode, args["eval_suite"])).encode()
        if "only" in args and "exclude" in args:
            raise InvalidInput("Choose only or exclude")
        for key in ("only", "exclude"):
            for item in args.get(key, []):
                argv.append(f"--{key}={item}")
        for key, (flag, schema) in GATE_RULES.items():
            items = args.get(key, [])
            for item in [items] if isinstance(items, str) else items:
                if len(item.encode()) > schema["maxLength"]:
                    raise InvalidInput(f"{key} exceeds byte limit")
                if key == "disjoint_relations":
                    pair = item.split(",")
                    if len(pair) != 2 or pair[0] == pair[1] or any(not v or len(v.encode()) > 256 for v in pair):
                        raise InvalidInput("Expected two distinct relations separated by a comma")
                argv.append(f"--{flag}={item}")
        if "overlap_threshold" in args:
            score = encode(args["overlap_threshold"])
            dec = _parse_decimal(args["overlap_threshold"])
            if not Decimal(0) < dec <= Decimal(1):
                raise InvalidInput("Expected overlap_threshold in (0, 1]")
            argv += ["--overlap-threshold", score]
    where = args.get("where", [])
    for predicate in [where] if isinstance(where, str) else where:
        if len(predicate.encode()) > 4096:
            raise InvalidInput("Predicate exceeds 4096 UTF-8 bytes")
        argv += ["--where", predicate]
    for key in ("memory", "dry_run", "json_fields", "no_dangling_edges", "values", "incoming", "explain"):
        if args.get(key):
            argv.append("--" + key.replace("_", "-"))
    return argv, data, rows
