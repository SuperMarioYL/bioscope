"""Tamper-evident hash-chained audit log for BioScope runs.

Every record is a JSON line whose ``record_hash`` is the SHA-256 digest of the
canonical JSON of the record without that field. The first record points at a
genesis hash of 64 zeros; each following record points at the previous record's
hash. ``verify_audit`` recomputes the chain and fails on any mismatch.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

GENESIS_HASH = "0" * 64


class AuditError(ValueError):
    """Raised when an audit log cannot be read or appended to safely."""


@dataclass(frozen=True)
class AuditVerification:
    passed: bool
    records: int
    error: str | None = None

    def __bool__(self) -> bool:
        return self.passed


def canonical_json(value: Any) -> str:
    """Serialize *value* deterministically for hashing."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def compute_record_hash(record: Mapping[str, Any]) -> str:
    """Return the hash of *record* with its ``record_hash`` field removed."""
    payload = {key: value for key, value in record.items() if key != "record_hash"}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _resolve_log_path(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_dir():
        return candidate / "audit.jsonl"
    return candidate


def _jsonable(value: Any) -> Any:
    as_dict = getattr(value, "as_dict", None)
    if callable(as_dict):
        return as_dict()
    return value


def load_records(path: str | Path) -> list[dict[str, Any]]:
    """Load and parse every JSON line of an audit log."""
    log_path = _resolve_log_path(path)
    try:
        text = log_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AuditError(f"cannot read audit log {log_path}: {exc}") from exc

    records: list[dict[str, Any]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            raise AuditError(f"audit log {log_path} line {number}: empty line")
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AuditError(
                f"audit log {log_path} line {number}: invalid JSON: {exc}"
            ) from exc
        if not isinstance(record, dict):
            raise AuditError(f"audit log {log_path} line {number}: expected a JSON object")
        records.append(record)
    return records


def append_record(
    path: str | Path,
    run_id: str,
    action: Mapping[str, Any],
    decision: Any,
    executed: bool,
    result: Mapping[str, Any] | None,
    *,
    ts: str | None = None,
) -> dict[str, Any]:
    """Append one record to the chain and return the stored record."""
    log_path = _resolve_log_path(path)
    existing = load_records(log_path) if log_path.exists() else []
    previous = existing[-1] if existing else None
    prev_hash = previous.get("record_hash") if previous is not None else GENESIS_HASH
    if not isinstance(prev_hash, str):
        raise AuditError(f"audit log {log_path}: last record has no record_hash")

    timestamp = ts or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    record: dict[str, Any] = {
        "seq": (int(previous["seq"]) + 1) if previous is not None else 1,
        "run_id": run_id,
        "ts": timestamp,
        "action": _jsonable(action),
        "decision": _jsonable(decision),
        "executed": bool(executed),
        "result": None if result is None else dict(result),
        "prev_hash": prev_hash,
    }
    record["record_hash"] = compute_record_hash(record)

    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
        handle.write("\n")
    return record


def verify_audit(path: str | Path) -> AuditVerification:
    """Verify hash integrity and chain linkage of an audit log."""
    log_path = _resolve_log_path(path)
    if not log_path.exists():
        return AuditVerification(False, 0, f"audit log not found: {log_path}")
    try:
        records = load_records(log_path)
    except AuditError as exc:
        return AuditVerification(False, 0, str(exc))

    if not records:
        return AuditVerification(False, 0, f"audit log is empty: {log_path}")

    expected_prev = GENESIS_HASH
    for index, record in enumerate(records, start=1):
        if record.get("prev_hash") != expected_prev:
            return AuditVerification(
                False,
                index,
                f"record {index}: prev_hash does not match the previous record",
            )
        computed = compute_record_hash(record)
        if record.get("record_hash") != computed:
            return AuditVerification(
                False, index, f"record {index}: record_hash mismatch"
            )
        expected_prev = computed

    return AuditVerification(True, len(records))


def verify(path: str | Path) -> AuditVerification:
    """Short alias for :func:`verify_audit`."""
    return verify_audit(path)
