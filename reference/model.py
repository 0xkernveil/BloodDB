"""Minimal in-memory behavioral oracle for BloodDB (normative reference).

Strictly implements docs/semantics.md for conformance and differential tests.
NOT a storage engine and NOT a performance baseline.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from typing import Any, Iterable

MAX_ID_BYTES = 256
MAX_DOC_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 64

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

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = EXIT_CODES.get(code, 1)

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


@dataclass(frozen=True)
class Record:
    rev: int
    id: str
    op: str  # "put" | "delete"
    doc: dict[str, Any] | None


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


def _measure_depth(value: Any, current: int = 0) -> int:
    if isinstance(value, dict):
        next_depth = current + 1
        if not value:
            return next_depth
        return max(_measure_depth(v, next_depth) for v in value.values())
    if isinstance(value, list):
        next_depth = current + 1
        if not value:
            return next_depth
        return max(_measure_depth(v, next_depth) for v in value)
    return current


def parse_and_validate_json_object(
    raw: str | bytes | dict[str, Any],
    *,
    max_doc_bytes: int = MAX_DOC_BYTES,
    max_depth: int = MAX_JSON_DEPTH,
) -> dict[str, Any]:
    """Validate raw JSON text/bytes (or dict) as a BloodDB JSON object."""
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
    elif isinstance(raw, str):
        raw_bytes = raw.encode("utf-8", errors="surrogatepass")
        try:
            raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BloodDBError("ERR_INVALID_JSON", f"Invalid UTF-8: {exc}") from exc
        if len(raw_bytes) > max_doc_bytes:
            raise BloodDBError(
                "ERR_LIMIT_EXCEEDED",
                f"Document exceeds max size ({len(raw_bytes)} > {max_doc_bytes} bytes)",
            )
        text = raw
    elif isinstance(raw, dict):
        # Re-serialize and parse to enforce identical constraints (no NaN, size, depth).
        try:
            text = json.dumps(raw, allow_nan=False, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise BloodDBError("ERR_INVALID_JSON", f"Invalid JSON value: {exc}") from exc
        if len(text.encode("utf-8")) > max_doc_bytes:
            raise BloodDBError(
                "ERR_LIMIT_EXCEEDED", f"Document exceeds max size ({max_doc_bytes} bytes)"
            )
    else:
        raise BloodDBError("ERR_INVALID_JSON", "Top-level document must be a JSON object")

    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_nonstandard_constant,
        )
    except BloodDBError:
        raise
    except RecursionError as exc:
        raise BloodDBError(
            "ERR_LIMIT_EXCEEDED", f"JSON nesting exceeds max depth ({max_depth})"
        ) from exc
    except json.JSONDecodeError as exc:
        raise BloodDBError("ERR_INVALID_JSON", f"Malformed JSON: {exc.msg}") from exc

    if not isinstance(parsed, dict):
        raise BloodDBError(
            "ERR_INVALID_JSON", "Top-level JSON value must be an object"
        )

    depth = _measure_depth(parsed)
    if depth > max_depth:
        raise BloodDBError(
            "ERR_LIMIT_EXCEEDED",
            f"JSON nesting depth {depth} exceeds limit {max_depth}",
        )
    return parsed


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

    def put(self, doc_id: str, doc: str | bytes | dict[str, Any]) -> dict[str, Any]:
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        valid_doc = parse_and_validate_json_object(
            doc, max_doc_bytes=self.max_doc_bytes, max_depth=self.max_depth
        )
        rev = self.latest_rev + 1
        rec = Record(rev=rev, id=valid_id, op="put", doc=deepcopy(valid_doc))
        self._log.append(rec)
        self._by_id.setdefault(valid_id, []).append(rec)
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
        rec = Record(rev=rev, id=valid_id, op="delete", doc=None)
        self._log.append(rec)
        chain.append(rec)
        return {"id": valid_id, "rev": rev, "op": "delete"}

    def restore(self, doc_id: str, *, rev: int) -> dict[str, Any]:
        valid_id = validate_id(doc_id, max_id_bytes=self.max_id_bytes)
        target = self._resolve_at_rev(valid_id, rev)
        if target is None or target.op == "delete":
            raise BloodDBError(
                "ERR_NOT_FOUND",
                f"Document {valid_id} was not live at revision {rev}",
            )
        new_rev = self.latest_rev + 1
        rec = Record(rev=new_rev, id=valid_id, op="put", doc=deepcopy(target.doc))
        self._log.append(rec)
        self._by_id[valid_id].append(rec)
        return {
            "id": valid_id,
            "rev": new_rev,
            "restored_from_rev": target.rev,
            "op": "restore",
        }

    def import_jsonl(
        self, lines: Iterable[str], *, id_field: str = "id"
    ) -> dict[str, Any]:
        if not isinstance(id_field, str) or not id_field:
            raise BloodDBError("ERR_INVALID_ARG", "id_field must be a non-empty string")
        imported = 0
        for line_no, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                obj = parse_and_validate_json_object(
                    stripped,
                    max_doc_bytes=self.max_doc_bytes,
                    max_depth=self.max_depth,
                )
                if id_field not in obj:
                    raise BloodDBError(
                        "ERR_INVALID_ID",
                        f"Missing id_field {id_field!r} on line {line_no}",
                    )
                doc_id = validate_id(obj[id_field], max_id_bytes=self.max_id_bytes)
                self.put(doc_id, obj)
                imported += 1
            except BloodDBError as exc:
                raise BloodDBError(
                    exc.code,
                    f"Import failed at line {line_no} after {imported} records: {exc.message}",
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
