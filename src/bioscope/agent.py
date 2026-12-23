"""Single-turn planning and gated execution for BioScope runs.

The agent asks a provider for one list of action proposals, validates every
proposal against the ActionProposal schema (failing closed, with no retry),
then evaluates each action with the pure gate. Only ALLOW actions reach a tool
adapter; every decision, including DENY and NEEDS_APPROVAL, is appended to the
hash-chained audit log under ``<output_root>/<run_id>/``.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from bioscope import audit, gate, tools
from bioscope.gate import Outcome
from bioscope.providers import ProviderError

ACTION_TOOLS = frozenset({"bam_stats", "vcf_filter", "h5ad_qc", "variant_call"})
PROPOSAL_KEYS = frozenset(
    {"tool", "resource_uri", "data_class", "params", "rationale", "requires_network"}
)
PARAM_KEYS = frozenset({"record_limit"})


class AgentError(ValueError):
    """Raised when a task or a provider's proposals violate the schema."""


@dataclass(frozen=True)
class RunResult:
    run_id: str
    run_dir: Path
    contract_id: str
    provider_driver: str
    records: list[dict[str, Any]]


def validate_task(task: Any) -> tuple[str, list[Any]]:
    """Return ``(goal, scripted_proposals)`` from a task mapping."""
    if not isinstance(task, Mapping):
        raise AgentError("task must be a YAML mapping with goal and scripted_proposals")
    goal = task.get("goal")
    if not isinstance(goal, str) or not goal.strip():
        raise AgentError("task.goal: expected a non-empty string")
    proposals = task.get("scripted_proposals")
    if not isinstance(proposals, list):
        raise AgentError("task.scripted_proposals: expected a list")
    return goal, proposals


def validate_proposal(raw: Any, index: int) -> dict[str, Any]:
    """Validate and normalize one ActionProposal mapping."""
    where = f"proposal[{index}]"
    if not isinstance(raw, Mapping):
        raise AgentError(f"{where}: expected a mapping")

    keys = set(raw.keys())
    missing = PROPOSAL_KEYS - keys
    if missing:
        raise AgentError(
            f"{where}: missing required field(s): " + ", ".join(sorted(missing))
        )
    extra = keys - PROPOSAL_KEYS
    if extra:
        raise AgentError(
            f"{where}: unexpected field(s): " + ", ".join(sorted(extra))
        )

    tool = raw["tool"]
    if not isinstance(tool, str) or tool not in ACTION_TOOLS:
        raise AgentError(
            f"{where}.tool: expected one of " + ", ".join(sorted(ACTION_TOOLS))
        )

    resource_uri = raw["resource_uri"]
    if not isinstance(resource_uri, str) or not resource_uri.strip():
        raise AgentError(f"{where}.resource_uri: expected a non-empty string")

    data_class = raw["data_class"]
    if not isinstance(data_class, str) or not data_class.strip():
        raise AgentError(f"{where}.data_class: expected a non-empty string")

    raw_params = raw["params"]
    if not isinstance(raw_params, Mapping):
        raise AgentError(f"{where}.params: expected a mapping")
    extra_params = set(raw_params.keys()) - PARAM_KEYS
    if extra_params:
        raise AgentError(
            f"{where}.params: unexpected field(s): "
            + ", ".join(sorted(extra_params))
        )
    params: dict[str, Any] = {}
    if "record_limit" in raw_params:
        record_limit = raw_params["record_limit"]
        if (
            isinstance(record_limit, bool)
            or not isinstance(record_limit, int)
            or record_limit < 0
        ):
            raise AgentError(
                f"{where}.params.record_limit: expected a non-negative integer"
            )
        params["record_limit"] = record_limit

    rationale = raw["rationale"]
    if not isinstance(rationale, str) or not rationale.strip():
        raise AgentError(f"{where}.rationale: expected a non-empty string")

    requires_network = raw["requires_network"]
    if not isinstance(requires_network, bool):
        raise AgentError(f"{where}.requires_network: expected a boolean")

    return {
        "tool": tool,
        "resource_uri": resource_uri,
        "data_class": data_class,
        "params": params,
        "rationale": rationale,
        "requires_network": requires_network,
    }


def plan_turn(
    provider: Any,
    contract: Mapping[str, Any],
    task: Any,
) -> list[dict[str, Any]]:
    """Ask *provider* once for proposals and validate them without retrying."""
    goal, scripted = validate_task(task)
    raw = provider.plan(goal, scripted_proposals=scripted, contract=contract)
    if not isinstance(raw, list):
        raise AgentError("provider must return a JSON array of action proposals")
    if not raw:
        raise AgentError("provider returned no action proposals")
    return [validate_proposal(item, index) for index, item in enumerate(raw, start=1)]


def _new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run-{stamp}-{secrets.token_hex(3)}"


def run_contract(
    provider: Any,
    contract: Mapping[str, Any],
    task: Any,
    *,
    run_id: str | None = None,
) -> RunResult:
    """Plan once, gate every proposal and execute only approved actions."""
    proposals = plan_turn(provider, contract, task)

    limits = contract["protocol"].get("limits", {})
    output_root = limits.get("output_root") or "runs"
    identifier = run_id or _new_run_id()
    run_dir = Path(output_root) / identifier
    run_dir.mkdir(parents=True, exist_ok=False)
    log_path = run_dir / "audit.jsonl"

    records: list[dict[str, Any]] = []
    for proposal in proposals:
        decision = gate.decision(proposal, contract)
        executed = decision.outcome == Outcome.ALLOW
        result = tools.execute(proposal, output_dir=run_dir) if executed else None
        records.append(
            audit.append_record(
                log_path,
                identifier,
                proposal,
                decision,
                executed,
                result,
            )
        )

    return RunResult(
        run_id=identifier,
        run_dir=run_dir,
        contract_id=contract["contract_id"],
        provider_driver=getattr(provider, "driver", "unknown"),
        records=records,
    )


def summarize_records(records: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Flatten audit records into the demo-results action list."""
    summaries: list[dict[str, Any]] = []
    for record in records:
        decision = record.get("decision", {})
        result = record.get("result")
        ok = bool(result.get("ok")) if isinstance(result, Mapping) else False
        action = record.get("action", {})
        summaries.append(
            {
                "seq": record.get("seq"),
                "tool": action.get("tool"),
                "resource_uri": action.get("resource_uri"),
                "outcome": decision.get("outcome"),
                "rule": decision.get("rule"),
                "executed": record.get("executed"),
                "ok": ok,
            }
        )
    return summaries


__all__ = [
    "AgentError",
    "ProviderError",
    "RunResult",
    "plan_turn",
    "run_contract",
    "summarize_records",
    "validate_proposal",
    "validate_task",
]
