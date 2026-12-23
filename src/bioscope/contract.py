"""Compile ethics approval and protocol YAML documents into a scope contract.

A compiled contract carries the approval clauses next to the actions they
authorize, so every later gate decision can cite a clause. Compilation fails
closed: malformed input, unknown tools or data classes, dangling clause
references and expired approvals are rejected with a deterministic error.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import yaml

DATA_CLASSES = frozenset({"human_blood", "clinical", "synthetic"})
ADAPTER_TOOLS = frozenset({"bam_stats", "vcf_filter", "h5ad_qc"})
ACTION_TOOLS = ADAPTER_TOOLS | {"variant_call"}


class ContractError(ValueError):
    """Raised when ethics approval or protocol input cannot be compiled."""


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _load_yaml(path: str | Path, label: str) -> dict[str, Any]:
    source = Path(path)
    try:
        with source.open("r", encoding="utf-8") as handle:
            document = yaml.safe_load(handle)
    except OSError as exc:
        raise ContractError(f"{label}: cannot read {source}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ContractError(f"{label}: invalid YAML in {source}: {exc}") from exc
    if not isinstance(document, dict):
        raise ContractError(f"{label}: {source} must contain a YAML mapping")
    return document


def _require_string(
    mapping: dict[str, Any], key: str, where: str, errors: list[str]
) -> str | None:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{where}.{key}: expected a non-empty string")
        return None
    return value


def _validate_ethics(
    document: dict[str, Any], today: date, errors: list[str]
) -> tuple[dict[str, Any], set[str]]:
    where = "ethics_approval"
    approval_no = _require_string(document, "approval_no", where, errors)
    issued_by = _require_string(document, "issued_by", where, errors)

    raw_valid_until = document.get("valid_until")
    if isinstance(raw_valid_until, datetime):
        raw_valid_until = raw_valid_until.date()
    valid_until: date | None
    if isinstance(raw_valid_until, date):
        valid_until = raw_valid_until
    elif isinstance(raw_valid_until, str):
        try:
            valid_until = date.fromisoformat(raw_valid_until)
        except ValueError:
            errors.append(
                f"{where}.valid_until: expected an ISO date (YYYY-MM-DD), got {raw_valid_until!r}"
            )
            valid_until = None
    else:
        errors.append(f"{where}.valid_until: expected an ISO date (YYYY-MM-DD)")
        valid_until = None

    if valid_until is not None and valid_until < today:
        errors.append(
            f"{where}.valid_until: approval expired on {valid_until.isoformat()} "
            f"(compile date {today.isoformat()} UTC)"
        )

    raw_clauses = document.get("clauses")
    clauses: list[dict[str, str]] = []
    clause_ids: set[str] = set()
    if not isinstance(raw_clauses, list) or not raw_clauses:
        errors.append(f"{where}.clauses: expected a non-empty list")
    else:
        for index, clause in enumerate(raw_clauses):
            clause_where = f"{where}.clauses[{index}]"
            if not isinstance(clause, dict):
                errors.append(f"{clause_where}: expected a mapping")
                continue
            clause_id = _require_string(clause, "id", clause_where, errors)
            text = _require_string(clause, "text", clause_where, errors)
            if clause_id is not None:
                if clause_id in clause_ids:
                    errors.append(f"{clause_where}.id: duplicate clause id {clause_id!r}")
                clause_ids.add(clause_id)
            if clause_id is not None and text is not None:
                clauses.append({"id": clause_id, "text": text})

    ethics = {
        "approval_no": approval_no,
        "issued_by": issued_by,
        "valid_until": valid_until.isoformat() if valid_until is not None else None,
        "clauses": clauses,
    }
    return ethics, clause_ids


def _validate_limits(
    document: dict[str, Any], errors: list[str]
) -> dict[str, Any]:
    where = "protocol.limits"
    raw_limits = document.get("limits")
    if not isinstance(raw_limits, dict):
        errors.append(f"{where}: expected a mapping")
        return {}

    allow_network = raw_limits.get("allow_network")
    if not isinstance(allow_network, bool):
        errors.append(f"{where}.allow_network: expected a boolean")

    max_export_records = raw_limits.get("max_export_records")
    if (
        not isinstance(max_export_records, int)
        or isinstance(max_export_records, bool)
        or max_export_records < 0
    ):
        errors.append(f"{where}.max_export_records: expected a non-negative integer")

    output_root = _require_string(raw_limits, "output_root", where, errors)
    return {
        "allow_network": allow_network,
        "max_export_records": max_export_records,
        "output_root": output_root,
    }


def _validate_allowed_actions(
    document: dict[str, Any],
    data_classes: list[str],
    clause_ids: set[str],
    errors: list[str],
) -> list[dict[str, str]]:
    where = "protocol.allowed_actions"
    raw_actions = document.get("allowed_actions")
    allowed: list[dict[str, str]] = []
    if not isinstance(raw_actions, list) or not raw_actions:
        errors.append(f"{where}: expected a non-empty list")
        return allowed

    for index, action in enumerate(raw_actions):
        action_where = f"{where}[{index}]"
        if not isinstance(action, dict):
            errors.append(f"{action_where}: expected a mapping")
            continue

        action_id = _require_string(action, "action_id", action_where, errors)
        tool = _require_string(action, "tool", action_where, errors)
        if tool is not None and tool not in ADAPTER_TOOLS:
            errors.append(
                f"{action_where}.tool: unknown tool {tool!r}; expected one of "
                + ", ".join(sorted(ADAPTER_TOOLS))
            )
        resource_glob = _require_string(action, "resource_glob", action_where, errors)
        data_class = _require_string(action, "data_class", action_where, errors)
        if data_class is not None and data_class not in data_classes:
            errors.append(
                f"{action_where}.data_class: {data_class!r} is not declared in "
                "protocol.data_classes"
            )
        clause_ref = _require_string(action, "clause_ref", action_where, errors)
        if clause_ref is not None and clause_ref not in clause_ids:
            errors.append(
                f"{action_where}.clause_ref: unknown clause id {clause_ref!r}"
            )

        allowed.append(
            {
                "action_id": action_id,
                "tool": tool,
                "resource_glob": resource_glob,
                "data_class": data_class,
                "clause_ref": clause_ref,
            }
        )
    return allowed


def _validate_denied_actions(
    document: dict[str, Any], clause_ids: set[str], errors: list[str]
) -> list[dict[str, str]]:
    where = "protocol.denied_actions"
    raw_actions = document.get("denied_actions", [])
    if raw_actions is None:
        raw_actions = []
    denied: list[dict[str, str]] = []
    if not isinstance(raw_actions, list):
        errors.append(f"{where}: expected a list")
        return denied

    for index, action in enumerate(raw_actions):
        action_where = f"{where}[{index}]"
        if not isinstance(action, dict):
            errors.append(f"{action_where}: expected a mapping")
            continue

        tool = _require_string(action, "tool", action_where, errors)
        if tool is not None and tool != "*" and tool not in ACTION_TOOLS:
            errors.append(
                f"{action_where}.tool: unknown tool {tool!r}; expected '*' or one of "
                + ", ".join(sorted(ACTION_TOOLS))
            )
        resource_glob = _require_string(action, "resource_glob", action_where, errors)
        reason = _require_string(action, "reason", action_where, errors)
        clause_ref = _require_string(action, "clause_ref", action_where, errors)
        if clause_ref is not None and clause_ref not in clause_ids:
            errors.append(
                f"{action_where}.clause_ref: unknown clause id {clause_ref!r}"
            )

        denied.append(
            {
                "tool": tool,
                "resource_glob": resource_glob,
                "reason": reason,
                "clause_ref": clause_ref,
            }
        )
    return denied


def _validate_protocol(
    document: dict[str, Any], clause_ids: set[str], errors: list[str]
) -> dict[str, Any]:
    where = "protocol"
    protocol_id = _require_string(document, "protocol_id", where, errors)
    version = _require_string(document, "version", where, errors)

    raw_classes = document.get("data_classes")
    data_classes: list[str] = []
    if not isinstance(raw_classes, list) or not raw_classes:
        errors.append(f"{where}.data_classes: expected a non-empty list")
    else:
        for index, data_class in enumerate(raw_classes):
            class_where = f"{where}.data_classes[{index}]"
            if not isinstance(data_class, str) or data_class not in DATA_CLASSES:
                errors.append(
                    f"{class_where}: unknown data class {data_class!r}; expected one of "
                    + ", ".join(sorted(DATA_CLASSES))
                )
            else:
                data_classes.append(data_class)

    limits = _validate_limits(document, errors)
    allowed_actions = _validate_allowed_actions(
        document, data_classes, clause_ids, errors
    )
    denied_actions = _validate_denied_actions(document, clause_ids, errors)

    return {
        "protocol_id": protocol_id,
        "version": version,
        "data_classes": data_classes,
        "allowed_actions": allowed_actions,
        "denied_actions": denied_actions,
        "limits": limits,
    }


def compile_contract(
    ethics_path: str | Path,
    protocol_path: str | Path,
    *,
    today: date | None = None,
) -> dict[str, Any]:
    """Load, validate and combine ethics approval and protocol YAML documents."""
    ethics_document = _load_yaml(ethics_path, "ethics approval")
    protocol_document = _load_yaml(protocol_path, "protocol")

    errors: list[str] = []
    compile_date = today if today is not None else _utc_today()
    ethics, clause_ids = _validate_ethics(ethics_document, compile_date, errors)
    protocol = _validate_protocol(protocol_document, clause_ids, errors)
    if errors:
        raise ContractError(
            "contract validation failed:\n  - " + "\n  - ".join(errors)
        )

    return {
        "contract_id": f"{protocol['protocol_id']}@{protocol['version']}",
        "ethics_approval": ethics,
        "protocol": protocol,
    }


def write_contract(contract: dict[str, Any], output_path: str | Path) -> Path:
    """Write a compiled contract as deterministic YAML and return its path."""
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        yaml.safe_dump(
            contract,
            sort_keys=False,
            allow_unicode=True,
            default_flow_style=False,
        ),
        encoding="utf-8",
    )
    return destination
