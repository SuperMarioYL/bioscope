"""Evaluate action proposals against a compiled scope contract.

The gate is a pure function over a compiled contract and an action proposal.
It performs no I/O and applies the six ordered rules from the plan: the first
matching rule decides the outcome, so a denied or out-of-scope action can never
reach an adapter.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fnmatch import fnmatchcase
from typing import Any, Mapping


class Outcome(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    NEEDS_APPROVAL = "NEEDS_APPROVAL"


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    rule: str
    clause_ref: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "outcome": self.outcome.value,
            "rule": self.rule,
            "clause_ref": self.clause_ref,
        }


def decision(action: Mapping[str, Any], contract: Mapping[str, Any]) -> Decision:
    """Return the first applicable decision for *action* under *contract*."""
    protocol = contract["protocol"]
    limits = protocol.get("limits", {})

    # 1. Network access is forbidden unless the approval limits allow it.
    if action.get("requires_network") and not limits.get("allow_network", False):
        return Decision(Outcome.DENY, "network_forbidden")

    # 2. Requested record export must stay within the approved ceiling.
    params = action.get("params") or {}
    record_limit = params.get("record_limit")
    if record_limit is not None and record_limit > limits.get("max_export_records", 0):
        return Decision(Outcome.DENY, "limit_exceeded")

    tool = action.get("tool")
    resource_uri = action.get("resource_uri", "")

    # 3. An explicit denial always blocks the action.
    for denied in protocol.get("denied_actions", []) or []:
        denied_tool = denied.get("tool")
        if (denied_tool == "*" or denied_tool == tool) and fnmatchcase(
            resource_uri, denied.get("resource_glob", "*")
        ):
            return Decision(Outcome.DENY, "denied_action", denied.get("clause_ref"))

    allowed_actions = protocol.get("allowed_actions", []) or []

    # 4. Tools without any approved scope require a fresh approval.
    if tool not in {entry.get("tool") for entry in allowed_actions}:
        return Decision(Outcome.NEEDS_APPROVAL, "tool_not_allowed")

    # 5. The resource and data class must both fall under an approved entry.
    data_class = action.get("data_class")
    for entry in allowed_actions:
        if (
            entry.get("tool") == tool
            and fnmatchcase(resource_uri, entry.get("resource_glob", "*"))
            and entry.get("data_class") == data_class
        ):
            return Decision(Outcome.ALLOW, "allowed_action", entry.get("clause_ref"))

    return Decision(Outcome.DENY, "resource_or_class_out_of_scope")
