"""Minimal in-memory behavioral oracle for BloodDB (normative reference).

Strictly implements docs/semantics.md v0.2 for conformance and differential tests.
Preserves exact validated UTF-8 JSON payload bytes, enforces strict numeric and
UTF-8 surrogate validation, and prevents recursion/digit-length crashes.
NOT a storage engine and NOT a performance baseline.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any, Iterable

MAX_ID_BYTES = 256
MAX_DOC_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 64
MAX_NUMBER_CHARS = 128
I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1

EXIT_CODES: dict[str, int] = {
    "ERR_IO": 1,
    "ERR_INTERNAL": 1,
    "ERR_INVALID_ARG": 2,
    "ERR_INVALID_ID": 2,
    "ERR_INVALID_JSON": 2,
    "ERR_DUPLICATE_KEY": 2,
    "ERR_LIMIT_EXCEEDED": 2,
    "ERR_ALREADY_EXISTS": 2,
    "ERR_NOT_FOUND": 3,
    "ERR_REV_OUT_OF_RANGE": 3,
    "ERR_CORRUPT": 4,
    "ERR_UNSUPPORTED_VERSION": 4,
    "ERR_TORN_TAIL": 4,
}


class BloodDBError(Exception):
    """Typed BloodDB specification error with stable code and CLI exit code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = EXIT_CODES.get(code, 1)
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        err.update(self.details)
        return {"error": err}


@dataclass(frozen=True)
class Record:
    rev: int
    id: str
    op: str  # "put" | "delete"
    doc: dict[str, Any] | None
    raw_payload: bytes | None = None


def validate_id(doc_id: Any, *, max_id_bytes: int = MAX_ID_BYTES) -> str:
    if not isinstance(doc_id, str):
        raise BloodDBError("ERR_INVALID_ID", "Document ID must be a string")
    if len(doc_id) == 0:
        raise BloodDBError("ERR_INVALID_ID", "Document ID must be non-empty")
    if "\x00" in doc_id or "\r" in doc_id or "\n" in doc_id:
        raise BloodDBError(
            "ERR_INVALID_ID", "Document ID must not contain NUL, CR, or LF"
        )
    try:
        encoded = doc_id.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise BloodDBError("ERR_INVALID_ID", f"Invalid UTF-8 in ID: {exc}") from exc
    if len(encoded) > max_id_bytes:
        raise BloodDBError(
            "ERR_LIMIT_EXCEEDED",
            f"Document ID exceeds max size ({len(encoded)} > {max_id_bytes} bytes)",
        )
    return doc_id


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise BloodDBError(
                "ERR_DUPLICATE_KEY", f"Duplicate JSON object key: {key!r}"
            )
        obj[key] = value
    return obj


def _reject_nonstandard_constant(token: str) -> Any:
    raise BloodDBError("ERR_INVALID_JSON", f"Non-standard JSON constant: {token}")


def _parse_strict_int(token: str) -> int:
    if len(token) > MAX_NUMBER_CHARS:
        raise BloodDBError(
            "ERR_LIMIT_EXCEEDED",
            f"JSON integer literal exceeds {MAX_NUMBER_CHARS} chars",
        )
    try:
        val = int(token)
    except ValueError as exc:
        raise BloodDBError("ERR_INVALID_JSON", f"Invalid integer: {exc}") from exc
    if val < I64_MIN or val > I64_MAX:
        raise BloodDBError(
            "ERR_INVALID_JSON",
            "JSON integer out of signed 64-bit range [-2^63, 2^63 - 1]",
        )
    return val


def _parse_strict_float(token: str) -> float:
    if len(token) > MAX_NUMBER_CHARS:
        raise BloodDBError(
            "ERR_LIMIT_EXCEEDED",
            f"JSON number literal exceeds {MAX_NUMBER_CHARS} chars",
        )
    val = float(token)
    if not math.isfinite(val):
        raise BloodDBError(
            "ERR_INVALID_JSON",
            "JSON float overflows finite IEEE-754 double range",
        )
    # Reject silent underflow of non-zero mantissa to 0.0 (e.g., 1e-400)
    if val == 0.0:
        mantissa = token.lower().split("e", 1)[0]
        if any(ch in "123456789" for ch in mantissa):
            raise BloodDBError(
                "ERR_INVALID_JSON",
                "JSON float underflows IEEE-754 double precision to zero",
            )
    return val


def _check_json_depth_iterative(text: str, max_depth: int) -> None:
    """Iteratively enforce JSON nesting depth before json.loads to prevent RecursionError."""
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{" or ch == "[":
            depth += 1
            if depth > max_depth:
                raise BloodDBError(
                    "ERR_LIMIT_EXCEEDED",
                    f"JSON nesting depth exceeds limit {max_depth}",
                )
        elif ch == "}" or ch == "]":
            depth -= 1


def _validate_no_surrogates_iterative(root: Any) -> None:
    """Ensure every string key/value is valid UTF-8 (rejects unpaired UTF-16 surrogates)."""
    stack: list[Any] = [root]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            try:
                item.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise BloodDBError(
                    "ERR_INVALID_JSON",
                    "JSON string contains unpaired Unicode surrogate",
                ) from exc
        elif isinstance(item, dict):
            for k, v in item.items():
                stack.append(k)
                stack.append(v)
        elif isinstance(item, list):
            stack.extend(item)


def parse_and_validate_json_object(
    raw: str | bytes | dict[str, Any],
    *,
    max_doc_bytes: int = MAX_DOC_BYTES,
    max_depth: int = MAX_JSON_DEPTH,
) -> tuple[dict[str, Any], bytes]:
    """Validate raw JSON text/bytes (or dict) and return (parsed_obj, raw_utf8_bytes)."""
    if isinstance(raw, bytes):
        if len(raw) > max_doc_bytes:
            raise BloodDBError(
                "ERR_LIMIT_EXCEEDED",
                f"Document exceeds max size ({len(raw)} > {max_doc_bytes} bytes)",
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BloodDBError("ERR_INVALID_JSON", f"Invalid UTF-8: {exc}") from exc
        raw_bytes = raw
    elif isinstance(raw, str):
        try:
            raw_bytes = raw.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise BloodDBError("ERR_INVALID_JSON", f"Invalid UTF-8: {exc}") from exc
        if len(raw_bytes) > max_doc_bytes:
            raise BloodDBError(
                "ERR_LIMIT_EXCEEDED",
                f"Document exceeds max size ({len(raw_bytes)} > {max_doc_bytes} bytes)",
            )
        text = raw
    elif isinstance(raw, dict):
        try:
            text = json.dumps(
                raw, separators=(",", ":"), allow_nan=False, ensure_ascii=False
            )
            raw_bytes = text.encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise BloodDBError("ERR_INVALID_JSON", f"Invalid JSON value: {exc}") from exc
        if len(raw_bytes) > max_doc_bytes:
            raise BloodDBError(
                "ERR_LIMIT_EXCEEDED",
                f"Document exceeds max size ({len(raw_bytes)} > {max_doc_bytes} bytes)",
            )
    else:
        raise BloodDBError("ERR_INVALID_JSON", "Top-level document must be a JSON object")

    # Iterative depth guard prevents Python RecursionError on deeply nested arrays/objects
    _check_json_depth_iterative(text, max_depth)

    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_nonstandard_constant,
            parse_int=_parse_strict_int,
            parse_float=_parse_strict_float,
        )
    except BloodDBError:
        raise
    except RecursionError as exc:
        raise BloodDBError(
            "ERR_LIMIT_EXCEEDED", f"JSON nesting exceeds max depth ({max_depth})"
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise BloodDBError("ERR_INVALID_JSON", f"Malformed JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise BloodDBError(
            "ERR_INVALID_JSON", "Top-level JSON value must be an object"
        )

    _validate_no_surrogates_iterative(parsed)
    return parsed, raw_bytes


def canonical_json(obj: Any) -> str:
    """Deterministic compact JSON serialization for cross-engine hash parity."""
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def normalized_lines_sha256(lines: Iterable[str]) -> str:
    """SHA-256 of canonical UTF-8 LF-terminated lines."""
    h = hashlib.sha256()
    for line in lines:
        h.update(line.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def split_jsonl_strict(text: str) -> list[str]:
    """Split JSONL strictly on LF (stripping trailing CR only); never splits on U+2028/U+2029."""
    if not text:
        return []
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


class BloodDBOracle:
    """In-memory behavioral reference model for BloodDB P0 semantics."""

    def __init__(
        self,
        *,
        max_id_bytes: int = MAX_ID_BYTES,
        max_doc_bytes: int = MAX_DOC_BYTES,
        max_depth: int = MAX_JSON_DEPTH,
    ) -> None:
        self.max_id_bytes = max_id_bytes
        self.max_doc_bytes = max_doc_bytes
        self.max_depth = max_depth
        self._log: list[Record] = []
        self._by_id: dict[str, list[Record]] = {}

    @property
    def latest_rev(self) -> int:
        return len(self._log)

    def _append_put(self, valid_id: str, valid_doc: dict[str, Any], raw_bytes: bytes) -> int:
        rev = self.latest_rev + 1
        rec = Record(
            rev=rev,
            id=valid_id,
            op="put",
            doc=deepcopy(valid_doc),
            raw_payload=raw_bytes,
        )
        self._log.append(rec)
        self._by_id.setdefault(valid_id, []).append(rec)
        return rev

    def put(self, doc_id: str, doc: str | bytes | dict[str, Any]) -> dict[str, Any]:
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        valid_doc, raw_bytes = parse_and_validate_json_object(
            doc, max_doc_bytes=self.max_doc_bytes, max_depth=self.max_depth
        )
        rev = self._append_put(valid_id, valid_doc, raw_bytes)
        return {"id": valid_id, "rev": rev, "op": "put"}

    def _resolve_at_rev(self, valid_id: str, rev: int) -> Record | None:
        if not isinstance(rev, int) or isinstance(rev, bool) or rev < 1:
            raise BloodDBError("ERR_INVALID_ARG", "Revision must be an integer >= 1")
        if rev > self.latest_rev:
            raise BloodDBError(
                "ERR_REV_OUT_OF_RANGE",
                f"Revision {rev} exceeds latest revision {self.latest_rev}",
            )
        chain = self._by_id.get(valid_id)
        if not chain:
            return None
        for rec in reversed(chain):
            if rec.rev <= rev:
                return rec
        return None

    def get(self, doc_id: str, *, rev: int | None = None) -> dict[str, Any]:
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        if rev is None:
            chain = self._by_id.get(valid_id)
            if not chain or chain[-1].op == "delete":
                raise BloodDBError("ERR_NOT_FOUND", f"Document not found: {valid_id}")
            rec = chain[-1]
            return {"id": valid_id, "rev": rec.rev, "doc": deepcopy(rec.doc)}

        rec = self._resolve_at_rev(valid_id, rev)
        if rec is None or rec.op == "delete":
            raise BloodDBError(
                "ERR_NOT_FOUND",
                f"Document {valid_id} not live at revision {rev}",
            )
        return {
            "id": valid_id,
            "rev": rec.rev,
            "requested_rev": rev,
            "doc": deepcopy(rec.doc),
        }

    def get_raw_payload(self, doc_id: str, *, rev: int | None = None) -> bytes:
        """Return exact stored UTF-8 JSON bytes (for byte-identical restore verification)."""
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        if rev is None:
            chain = self._by_id.get(valid_id)
            if not chain or chain[-1].op == "delete" or chain[-1].raw_payload is None:
                raise BloodDBError("ERR_NOT_FOUND", f"Document not found: {valid_id}")
            return chain[-1].raw_payload
        rec = self._resolve_at_rev(valid_id, rev)
        if rec is None or rec.op == "delete" or rec.raw_payload is None:
            raise BloodDBError(
                "ERR_NOT_FOUND", f"Document {valid_id} not live at revision {rev}"
            )
        return rec.raw_payload

    def history(self, doc_id: str) -> dict[str, Any]:
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        chain = self._by_id.get(valid_id)
        if not chain:
            raise BloodDBError("ERR_NOT_FOUND", f"Document has no history: {valid_id}")
        return {
            "id": valid_id,
            "revisions": [
                {"rev": r.rev, "op": r.op, "doc": deepcopy(r.doc)} for r in chain
            ],
        }

    def delete(self, doc_id: str) -> dict[str, Any]:
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        chain = self._by_id.get(valid_id)
        if not chain or chain[-1].op == "delete":
            raise BloodDBError(
                "ERR_NOT_FOUND", f"Cannot delete missing document: {valid_id}"
            )
        rev = self.latest_rev + 1
        rec = Record(rev=rev, id=valid_id, op="delete", doc=None, raw_payload=None)
        self._log.append(rec)
        chain.append(rec)
        return {"id": valid_id, "rev": rev, "op": "delete"}

    def restore(self, doc_id: str, *, rev: int) -> dict[str, Any]:
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        target = self._resolve_at_rev(valid_id, rev)
        if target is None or target.op == "delete" or target.raw_payload is None:
            raise BloodDBError(
                "ERR_NOT_FOUND",
                f"Document {valid_id} was not live at revision {rev}",
            )
        new_rev = self._append_put(valid_id, target.doc or {}, target.raw_payload)
        return {
            "id": valid_id,
            "rev": new_rev,
            "restored_from_rev": target.rev,
            "op": "restore",
        }

    def import_jsonl(
        self, lines: Iterable[str] | str, *, id_field: str = "id"
    ) -> dict[str, Any]:
        if not isinstance(id_field, str) or not id_field:
            raise BloodDBError("ERR_INVALID_ARG", "id_field must be a non-empty string")
        line_iter = split_jsonl_strict(lines) if isinstance(lines, str) else lines
        imported = 0
        for line_no, raw_line in enumerate(line_iter, start=1):
            # Strip trailing CR only; check emptiness without mutating payload bytes
            if raw_line.endswith("\r"):
                raw_line = raw_line[:-1]
            if raw_line == "" or raw_line.strip(" \t") == "":
                continue
            try:
                # Single-pass validation on original raw bytes (zero re-serialization!)
                obj, raw_bytes = parse_and_validate_json_object(
                    raw_line,
                    max_doc_bytes=self.max_doc_bytes,
                    max_depth=self.max_depth,
                )
                if id_field not in obj:
                    raise BloodDBError(
                        "ERR_INVALID_ID",
                        f"Missing id_field {id_field!r} on line {line_no}",
                    )
                doc_id = validate_id(obj[id_field], max_id_bytes=self.max_id_bytes)
                self._append_put(doc_id, obj, raw_bytes)
                imported += 1
            except BloodDBError as exc:
                raise BloodDBError(
                    exc.code,
                    f"Import failed at line {line_no} after {imported} records: {exc.message}",
                    details={"line": line_no, "imported": imported},
                ) from exc
        return {"imported": imported, "latest_rev": self.latest_rev}

    def export_jsonl(self, *, all_revisions: bool = False) -> list[str]:
        if all_revisions:
            return [
                canonical_json({"id": r.id, "rev": r.rev, "op": r.op, "doc": r.doc})
                for r in self._log
            ]
        live_ids = sorted(
            (doc_id for doc_id, chain in self._by_id.items() if chain[-1].op == "put"),
            key=lambda s: s.encode("utf-8"),
        )
        out: list[str] = []
        for doc_id in live_ids:
            rec = self._by_id[doc_id][-1]
            out.append(canonical_json({"id": rec.id, "rev": rec.rev, "doc": rec.doc}))
        return out
