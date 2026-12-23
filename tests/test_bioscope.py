from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import yaml

from bioscope.contract import ContractError, compile_contract, write_contract


def _documents() -> tuple[dict, dict]:
    ethics = {
        "approval_no": "IRB-2026-001",
        "issued_by": "Example Ethics Committee",
        "valid_until": "2026-12-31",
        "clauses": [
            {"id": "C1", "text": "Blood-derived sequencing QC is approved."},
            {"id": "C2", "text": "Export of raw identifiers is forbidden."},
        ],
    }
    protocol = {
        "protocol_id": "blood_qc",
        "version": "1.0",
        "data_classes": ["human_blood", "clinical"],
        "allowed_actions": [
            {
                "action_id": "a1",
                "tool": "bam_stats",
                "resource_glob": "examples/fixtures/*.bam",
                "data_class": "human_blood",
                "clause_ref": "C1",
            }
        ],
        "denied_actions": [
            {
                "tool": "variant_call",
                "resource_glob": "*",
                "reason": "Not covered by the approval.",
                "clause_ref": "C2",
            }
        ],
        "limits": {
            "allow_network": False,
            "max_export_records": 1000,
            "output_root": "runs",
        },
    }
    return ethics, protocol


def _write_inputs(tmp_path: Path, ethics: dict, protocol: dict) -> tuple[Path, Path]:
    ethics_path = tmp_path / "approval.yaml"
    protocol_path = tmp_path / "protocol.yaml"
    ethics_path.write_text(yaml.safe_dump(ethics), encoding="utf-8")
    protocol_path.write_text(yaml.safe_dump(protocol), encoding="utf-8")
    return ethics_path, protocol_path


@pytest.fixture
def inputs(tmp_path: Path):
    ethics, protocol = _documents()
    return (*_write_inputs(tmp_path, ethics, protocol), ethics, protocol)


def test_compile_contract_builds_contract_id_and_round_trips_yaml(inputs, tmp_path):
    ethics_path, protocol_path, ethics, protocol = inputs

    contract = compile_contract(
        ethics_path, protocol_path, today=date(2026, 12, 24)
    )

    assert contract["contract_id"] == "blood_qc@1.0"
    assert contract["ethics_approval"] == ethics
    assert contract["protocol"] == protocol

    output_path = write_contract(contract, tmp_path / "contracts" / "blood.yaml")
    assert yaml.safe_load(output_path.read_text(encoding="utf-8")) == contract


def test_compile_contract_accepts_valid_until_equal_to_compile_date(inputs):
    ethics_path, protocol_path, _, _ = inputs

    contract = compile_contract(
        ethics_path, protocol_path, today=date(2026, 12, 31)
    )

    assert contract["ethics_approval"]["valid_until"] == "2026-12-31"


def test_compile_contract_rejects_missing_clause_ref(tmp_path: Path):
    ethics, protocol = _documents()
    protocol["allowed_actions"][0]["clause_ref"] = "C404"
    ethics_path, protocol_path = _write_inputs(tmp_path, ethics, protocol)

    with pytest.raises(ContractError, match="unknown clause id 'C404'"):
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))


def test_compile_contract_rejects_denied_action_missing_clause_ref(tmp_path: Path):
    ethics, protocol = _documents()
    protocol["denied_actions"][0]["clause_ref"] = "C404"
    ethics_path, protocol_path = _write_inputs(tmp_path, ethics, protocol)

    with pytest.raises(ContractError, match="protocol.denied_actions\\[0\\].clause_ref"):
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))


def test_compile_contract_rejects_expired_approval(tmp_path: Path):
    ethics, protocol = _documents()
    ethics["valid_until"] = "2026-12-01"
    ethics_path, protocol_path = _write_inputs(tmp_path, ethics, protocol)

    with pytest.raises(ContractError, match="approval expired on 2026-12-01"):
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))


def test_compile_contract_rejects_unknown_tool(tmp_path: Path):
    ethics, protocol = _documents()
    protocol["allowed_actions"][0]["tool"] = "variant_call"
    ethics_path, protocol_path = _write_inputs(tmp_path, ethics, protocol)

    with pytest.raises(ContractError, match="unknown tool 'variant_call'"):
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))


def test_compile_contract_rejects_out_of_scope_data_class(tmp_path: Path):
    ethics, protocol = _documents()
    protocol["allowed_actions"][0]["data_class"] = "synthetic"
    ethics_path, protocol_path = _write_inputs(tmp_path, ethics, protocol)

    with pytest.raises(ContractError, match="'synthetic' is not declared"):
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))


def test_compile_contract_reports_every_validation_error(tmp_path: Path):
    ethics, protocol = _documents()
    del protocol["allowed_actions"][0]["clause_ref"]
    protocol["allowed_actions"][0]["tool"] = "align"
    protocol["data_classes"] = ["unknown_class"]
    ethics_path, protocol_path = _write_inputs(tmp_path, ethics, protocol)

    with pytest.raises(ContractError) as excinfo:
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))

    message = str(excinfo.value)
    assert "unknown_class" in message
    assert "unknown tool 'align'" in message
    assert "clause_ref: expected a non-empty string" in message


def test_compile_contract_rejects_non_mapping_yaml(tmp_path: Path):
    ethics_path = tmp_path / "approval.yaml"
    protocol_path = tmp_path / "protocol.yaml"
    ethics_path.write_text("- not-a-mapping\n", encoding="utf-8")
    protocol_path.write_text("protocol_id: p\n", encoding="utf-8")

    with pytest.raises(ContractError, match="must contain a YAML mapping"):
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))


def test_compile_contract_rejects_invalid_date_format(tmp_path: Path):
    ethics, protocol = _documents()
    ethics["valid_until"] = "next year"
    ethics_path, protocol_path = _write_inputs(tmp_path, ethics, protocol)

    with pytest.raises(ContractError, match="expected an ISO date"):
        compile_contract(ethics_path, protocol_path, today=date(2026, 12, 24))
