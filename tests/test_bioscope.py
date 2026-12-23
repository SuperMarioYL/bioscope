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


# --- gate ---------------------------------------------------------------

from bioscope import audit, gate, tools  # noqa: E402
import h5py  # noqa: E402
import json  # noqa: E402
import pysam  # noqa: E402


def _contract() -> dict:
    return {
        "contract_id": "blood_qc@1.0",
        "ethics_approval": {
            "approval_no": "IRB-2026-001",
            "issued_by": "Example Ethics Committee",
            "valid_until": "2026-12-31",
            "clauses": [
                {"id": "C1", "text": "Blood-derived sequencing QC is approved."},
                {"id": "C2", "text": "Export of raw identifiers is forbidden."},
            ],
        },
        "protocol": {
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
                },
                {
                    "action_id": "a2",
                    "tool": "vcf_filter",
                    "resource_glob": "examples/fixtures/*.vcf",
                    "data_class": "human_blood",
                    "clause_ref": "C1",
                },
                {
                    "action_id": "a3",
                    "tool": "h5ad_qc",
                    "resource_glob": "examples/fixtures/*.h5ad",
                    "data_class": "human_blood",
                    "clause_ref": "C1",
                },
            ],
            "denied_actions": [
                {
                    "tool": "vcf_filter",
                    "resource_glob": "examples/fixtures/protected.vcf",
                    "reason": "Protected sample.",
                    "clause_ref": "C2",
                }
            ],
            "limits": {
                "allow_network": False,
                "max_export_records": 100,
                "output_root": "runs",
            },
        },
    }


def _action(**overrides) -> dict:
    action = {
        "tool": "bam_stats",
        "resource_uri": "examples/fixtures/example.bam",
        "data_class": "human_blood",
        "params": {},
        "rationale": "QC statistics for the approved blood sample.",
        "requires_network": False,
    }
    action.update(overrides)
    return action


def test_gate_denies_network_when_forbidden():
    decision = gate.decision(_action(requires_network=True), _contract())
    assert decision.outcome == "DENY"
    assert decision.rule == "network_forbidden"
    assert decision.clause_ref is None


def test_gate_denies_record_limit_above_ceiling():
    denied = gate.decision(_action(params={"record_limit": 101}), _contract())
    assert denied.outcome == "DENY"
    assert denied.rule == "limit_exceeded"

    allowed = gate.decision(_action(params={"record_limit": 100}), _contract())
    assert allowed.outcome == "ALLOW"
    assert allowed.rule == "allowed_action"


def test_gate_limit_rule_precedes_denied_action():
    action = _action(
        tool="vcf_filter",
        resource_uri="examples/fixtures/protected.vcf",
        params={"record_limit": 101},
    )
    decision = gate.decision(action, _contract())
    assert decision.rule == "limit_exceeded"


def test_gate_denies_explicit_denied_action_with_clause():
    action = _action(tool="vcf_filter", resource_uri="examples/fixtures/protected.vcf")
    decision = gate.decision(action, _contract())
    assert decision.outcome == "DENY"
    assert decision.rule == "denied_action"
    assert decision.clause_ref == "C2"


def test_gate_denied_action_supports_wildcard_tool():
    contract = _contract()
    contract["protocol"]["denied_actions"] = [
        {"tool": "*", "resource_glob": "examples/fixtures/*.h5ad", "reason": "x", "clause_ref": "C2"}
    ]
    action = _action(tool="h5ad_qc", resource_uri="examples/fixtures/example.h5ad")
    decision = gate.decision(action, contract)
    assert decision.outcome == "DENY"
    assert decision.rule == "denied_action"
    assert decision.clause_ref == "C2"


def test_gate_requires_approval_for_tool_not_in_contract():
    decision = gate.decision(
        _action(tool="variant_call", resource_uri="examples/fixtures/example.bam"),
        _contract(),
    )
    assert decision.outcome == "NEEDS_APPROVAL"
    assert decision.rule == "tool_not_allowed"
    assert decision.clause_ref is None


def test_gate_denies_out_of_scope_resource_and_data_class():
    outside_resource = gate.decision(
        _action(resource_uri="other/example.bam"), _contract()
    )
    assert outside_resource.outcome == "DENY"
    assert outside_resource.rule == "resource_or_class_out_of_scope"

    outside_class = gate.decision(_action(data_class="clinical"), _contract())
    assert outside_class.outcome == "DENY"
    assert outside_class.rule == "resource_or_class_out_of_scope"


def test_gate_allows_matching_action_with_clause():
    decision = gate.decision(_action(), _contract())
    assert decision.outcome == "ALLOW"
    assert decision.rule == "allowed_action"
    assert decision.clause_ref == "C1"
    assert decision.as_dict() == {
        "outcome": "ALLOW",
        "rule": "allowed_action",
        "clause_ref": "C1",
    }


# --- tools --------------------------------------------------------------


def _write_bam(path: Path) -> Path:
    header = {"HD": {"VN": "1.6"}, "SQ": [{"SN": "chr1", "LN": 1000}]}
    with pysam.AlignmentFile(str(path), "wb", header=header) as out:
        for name, seq in [("r1", "ACGT"), ("r2", "ACGTAC"), ("r3", "ACGTACGT")]:
            segment = pysam.AlignedSegment()
            segment.query_name = name
            segment.query_sequence = seq
            segment.flag = 0
            segment.reference_id = 0
            segment.reference_start = 10
            segment.mapping_quality = 60
            segment.cigar = ((0, len(seq)),)
            segment.query_qualities = pysam.qualitystring_to_array("I" * len(seq))
            out.write(segment)
    return path


def _write_vcf(path: Path) -> Path:
    path.write_text(
        "##fileformat=VCFv4.2\n"
        "##FILTER=<ID=LowQual,Description=\"Low quality\">\n"
        "##contig=<ID=chr1,length=1000>\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
        "chr1\t10\t.\tA\tC\t50\tPASS\t.\n"
        "chr1\t20\t.\tG\tT\t20\tLowQual\t.\n"
        "chr1\t30\t.\tC\tT\t60\t.\t.\n",
        encoding="utf-8",
    )
    return path


def _write_h5ad(path: Path, n_obs: int = 4, n_vars: int = 5) -> Path:
    with h5py.File(path, "w") as root:
        root.create_dataset("X", shape=(n_obs, n_vars), dtype="f4")
        obs = root.create_group("obs")
        obs.create_dataset("index", data=[f"cell{i}" for i in range(n_obs)])
        obs.attrs["_index"] = "index"
        var = root.create_group("var")
        var.create_dataset("index", data=[f"gene{i}" for i in range(n_vars)])
        var.attrs["_index"] = "index"
    return path


def test_bam_stats_counts_reads_and_mean_read_length(tmp_path: Path):
    path = _write_bam(tmp_path / "example.bam")
    assert tools.bam_stats(path) == {"reads": 3, "mean_read_length": 6.0}
    assert tools.bam_stats(path, output_dir=tmp_path / "run") == {
        "reads": 3,
        "mean_read_length": 6.0,
    }


def test_vcf_filter_keeps_passing_records_and_applies_record_limit(tmp_path: Path):
    path = _write_vcf(tmp_path / "example.vcf")

    assert tools.vcf_filter(path) == {"total_variants": 3, "kept_variants": 2}
    assert tools.vcf_filter(path, params={"record_limit": 1}) == {
        "total_variants": 3,
        "kept_variants": 1,
    }

    out_dir = tmp_path / "run"
    assert tools.vcf_filter(path, output_dir=out_dir) == {
        "total_variants": 3,
        "kept_variants": 2,
    }
    written = out_dir / "filtered.vcf"
    assert written.exists()
    with pysam.VariantFile(str(written)) as handle:
        assert [(record.pos, list(record.filter.keys())) for record in handle] == [
            (10, ["PASS"]),
            (30, []),
        ]


def test_h5ad_qc_reads_obs_and_var_groups(tmp_path: Path):
    path = _write_h5ad(tmp_path / "example.h5ad")
    assert tools.h5ad_qc(path) == {"n_obs": 4, "n_vars": 5}


def test_h5ad_qc_falls_back_to_root_attributes(tmp_path: Path):
    path = tmp_path / "attrs.h5ad"
    with h5py.File(path, "w") as root:
        root.create_dataset("X", shape=(2, 3), dtype="f4")
        root.attrs["n_obs"] = 2
        root.attrs["n_vars"] = 3
    assert tools.h5ad_qc(path) == {"n_obs": 2, "n_vars": 3}


def test_execute_dispatches_and_reports_failures(tmp_path: Path):
    bam = _write_bam(tmp_path / "example.bam")
    result = tools.execute(
        _action(resource_uri=str(bam)), output_dir=tmp_path / "run"
    )
    assert result == {
        "ok": True,
        "summary": {"reads": 3, "mean_read_length": 6.0},
    }

    missing_adapter = tools.execute(_action(tool="variant_call"))
    assert missing_adapter["ok"] is False
    assert "no adapter" in missing_adapter["summary"]["error"]

    missing_file = tools.execute(_action(resource_uri=str(tmp_path / "absent.bam")))
    assert missing_file["ok"] is False
    assert "error" in missing_file["summary"]


# --- audit --------------------------------------------------------------


def _rewrite_log(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records),
        encoding="utf-8",
    )


def test_audit_appends_hash_chained_records_and_verifies(tmp_path: Path):
    log = tmp_path / "audit.jsonl"
    contract = _contract()
    first_action = _action()
    second_action = _action(tool="variant_call")
    first_decision = gate.decision(first_action, contract)
    second_decision = gate.decision(second_action, contract)

    first = audit.append_record(
        log,
        "run-1",
        first_action,
        first_decision,
        True,
        {"ok": True, "summary": {"reads": 3, "mean_read_length": 6.0}},
        ts="2026-12-24T00:00:00Z",
    )
    second = audit.append_record(
        log,
        "run-1",
        second_action,
        second_decision,
        False,
        None,
        ts="2026-12-24T00:00:01Z",
    )

    assert first["seq"] == 1
    assert first["prev_hash"] == audit.GENESIS_HASH
    assert first["record_hash"] == audit.compute_record_hash(first)
    assert first["decision"] == {
        "outcome": "ALLOW",
        "rule": "allowed_action",
        "clause_ref": "C1",
    }
    assert second["seq"] == 2
    assert second["prev_hash"] == first["record_hash"]
    assert second["record_hash"] == audit.compute_record_hash(second)
    assert second["executed"] is False
    assert second["result"] is None

    verification = audit.verify_audit(log)
    assert verification.passed is True
    assert verification.records == 2
    assert bool(verification) is True
    assert audit.verify(tmp_path).passed is True


def test_audit_verify_fails_when_record_content_is_tampered(tmp_path: Path):
    log = tmp_path / "audit.jsonl"
    action = _action()
    decision = gate.decision(action, _contract())
    audit.append_record(log, "run-1", action, decision, True, {"ok": True, "summary": {"reads": 3}})

    records = audit.load_records(log)
    records[0]["result"]["summary"]["reads"] = 4
    _rewrite_log(log, records)

    verification = audit.verify_audit(log)
    assert verification.passed is False
    assert "record_hash mismatch" in verification.error


def test_audit_verify_fails_when_prev_hash_is_tampered(tmp_path: Path):
    log = tmp_path / "audit.jsonl"
    action = _action()
    decision = gate.decision(action, _contract())
    audit.append_record(log, "run-1", action, decision, True, {"ok": True, "summary": {"reads": 3}})
    audit.append_record(log, "run-1", action, decision, True, {"ok": True, "summary": {"reads": 3}})

    records = audit.load_records(log)
    records[1]["prev_hash"] = "f" * 64
    _rewrite_log(log, records)

    verification = audit.verify_audit(log)
    assert verification.passed is False
    assert "prev_hash" in verification.error


def test_audit_verify_fails_when_first_record_is_removed(tmp_path: Path):
    log = tmp_path / "audit.jsonl"
    action = _action()
    decision = gate.decision(action, _contract())
    audit.append_record(log, "run-1", action, decision, True, {"ok": True, "summary": {"reads": 3}})
    audit.append_record(log, "run-1", action, decision, True, {"ok": True, "summary": {"reads": 3}})

    records = audit.load_records(log)
    _rewrite_log(log, records[1:])

    verification = audit.verify_audit(log)
    assert verification.passed is False
    assert "prev_hash" in verification.error


def test_audit_verify_fails_on_malformed_empty_or_missing_logs(tmp_path: Path):
    missing = audit.verify_audit(tmp_path / "missing.jsonl")
    assert missing.passed is False
    assert "not found" in missing.error

    empty_log = tmp_path / "empty.jsonl"
    empty_log.write_text("", encoding="utf-8")
    empty = audit.verify_audit(empty_log)
    assert empty.passed is False
    assert "empty" in empty.error

    bad_log = tmp_path / "bad.jsonl"
    bad_log.write_text("not-json\n", encoding="utf-8")
    bad = audit.verify_audit(bad_log)
    assert bad.passed is False
    assert "invalid JSON" in bad.error
