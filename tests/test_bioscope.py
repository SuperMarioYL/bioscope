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


# --- providers, agent, CLI and evidence documents -----------------------

import shutil  # noqa: E402
import threading  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

from typer.testing import CliRunner  # noqa: E402

from bioscope import agent, cli, providers  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = REPO_ROOT / "examples"


def _copy_examples_into(tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    shutil.copy(REPO_ROOT / "config.yaml", tmp_path / "config.yaml")
    return tmp_path


def _example_proposals() -> list[dict]:
    document = yaml.safe_load(
        (EXAMPLES / "tasks" / "qc_and_variant.yaml").read_text(encoding="utf-8")
    )
    return document["scripted_proposals"]


@contextmanager
def _local_stub(content: str, *, status: int = 200):
    """Serve one OpenAI-compatible chat/completions response on loopback."""
    state = {"requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            length = int(self.headers.get("content-length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            state["requests"].append({"path": self.path, "body": body})
            if status >= 400:
                payload = b"stub failure"
            else:
                payload = json.dumps(
                    {"choices": [{"message": {"role": "assistant", "content": content}}]}
                ).encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):  # noqa: A002 - silence test output
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_fixtures_init_writes_three_synthetic_fixtures(tmp_path: Path):
    written = cli.write_fixtures(tmp_path)

    assert [path.name for path in written] == [
        "example.bam",
        "example.vcf",
        "example.h5ad",
    ]
    assert all(path.stat().st_size > 0 for path in written)
    assert tools.bam_stats(written[0]) == {"reads": 6, "mean_read_length": 40.0}
    assert tools.vcf_filter(written[1]) == {"total_variants": 8, "kept_variants": 5}
    assert tools.h5ad_qc(written[2]) == {"n_obs": 6, "n_vars": 4}


def test_committed_example_contract_matches_compile_of_example_sources():
    compiled = compile_contract(
        EXAMPLES / "ethics" / "approval_blood.yaml",
        EXAMPLES / "protocols" / "blood_qc.yaml",
        today=date(2026, 12, 24),
    )
    committed = yaml.safe_load(
        (EXAMPLES / "contracts" / "blood_omics.yaml").read_text(encoding="utf-8")
    )
    assert committed == compiled
    assert committed["contract_id"] == "blood_qc@1.0"
    assert len(committed["protocol"]["allowed_actions"]) == 3
    assert len(committed["protocol"]["denied_actions"]) == 1


def test_repo_config_defaults_to_fixture_driver():
    config = providers.load_config(REPO_ROOT / "config.yaml")
    assert config.driver == "fixture"
    assert config.base_url == "http://127.0.0.1:8000/v1"
    assert config.model == "qwen2.5-32b-instruct"
    assert config.timeout_s == 60.0
    overridden = config.with_driver("openai_compatible")
    assert overridden.driver == "openai_compatible"


def test_load_config_validates_driver_endpoint_and_timeout(tmp_path: Path):
    def write_config(document: dict) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(document), encoding="utf-8")
        return path

    local = write_config(
        {
            "provider": {
                "driver": "openai_compatible",
                "base_url": "http://localhost:11434/v1",
                "model": "qwen2.5:32b",
                "timeout_s": 30,
            }
        }
    )
    config = providers.load_config(local)
    assert config.driver == "openai_compatible"
    assert config.timeout_s == 30.0

    remote = write_config(
        {
            "provider": {
                "driver": "openai_compatible",
                "base_url": "https://api.example.com/v1",
                "model": "qwen",
            }
        }
    )
    with pytest.raises(providers.ProviderError, match="localhost"):
        providers.load_config(remote)

    missing_model = write_config(
        {"provider": {"driver": "openai_compatible", "base_url": "http://127.0.0.1:8000/v1"}}
    )
    with pytest.raises(providers.ProviderError, match="model"):
        providers.load_config(missing_model)

    unknown_driver = write_config({"provider": {"driver": "cloud"}})
    with pytest.raises(providers.ProviderError, match="provider.driver"):
        providers.load_config(unknown_driver)

    bad_timeout = write_config({"provider": {"driver": "fixture", "timeout_s": 0}})
    with pytest.raises(providers.ProviderError, match="timeout_s"):
        providers.load_config(bad_timeout)

    with pytest.raises(providers.ProviderError, match="cannot read config"):
        providers.load_config(tmp_path / "absent.yaml")


def test_openai_compatible_provider_posts_once_and_parses_actions():
    proposals = _example_proposals()[:1]
    contract = yaml.safe_load(
        (EXAMPLES / "contracts" / "blood_omics.yaml").read_text(encoding="utf-8")
    )
    with _local_stub(json.dumps(proposals)) as (port, state):
        provider = providers.OpenAICompatibleProvider(
            base_url=f"http://127.0.0.1:{port}/v1",
            model="stub-qwen",
            timeout_s=5,
        )
        result = provider.plan("QC the approved fixtures", contract=contract)

    assert result == proposals
    assert len(state["requests"]) == 1
    request = state["requests"][0]
    assert request["path"] == "/v1/chat/completions"
    assert request["body"]["model"] == "stub-qwen"
    assert request["body"]["temperature"] == 0
    assert request["body"]["stream"] is False
    assert [message["role"] for message in request["body"]["messages"]] == [
        "system",
        "user",
    ]
    user_payload = json.loads(request["body"]["messages"][1]["content"])
    assert user_payload["goal"] == "QC the approved fixtures"
    assert user_payload["contract"]["contract_id"] == "blood_qc@1.0"


def test_openai_compatible_provider_fails_closed_without_retry():
    cases = [
        (json.dumps({"not": "a list"}), 200, "JSON array"),
        ("this is not json", 200, "not a JSON array"),
        ("[]", 500, "HTTP 500"),
    ]
    for content, status, match in cases:
        with _local_stub(content, status=status) as (port, state):
            provider = providers.OpenAICompatibleProvider(
                base_url=f"http://127.0.0.1:{port}/v1",
                model="stub-qwen",
                timeout_s=5,
            )
            with pytest.raises(providers.ProviderError, match=match):
                provider.plan("QC", contract=None)
        assert len(state["requests"]) == 1

    with pytest.raises(providers.ProviderError, match="localhost"):
        providers.OpenAICompatibleProvider(
            base_url="https://api.deepseek.com/v1", model="deepseek-chat"
        )


class _FakeProvider:
    driver = "fake"

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def plan(self, goal, *, scripted_proposals=None, contract=None):
        self.calls += 1
        return self.payload


def test_agent_validates_proposals_strictly_and_never_retries():
    contract = _contract()
    task = {"goal": "QC", "scripted_proposals": []}
    valid = _action()

    normalized = agent.plan_turn(_FakeProvider([valid]), contract, task)
    assert normalized == [
        {
            "tool": "bam_stats",
            "resource_uri": "examples/fixtures/example.bam",
            "data_class": "human_blood",
            "params": {},
            "rationale": "QC statistics for the approved blood sample.",
            "requires_network": False,
        }
    ]

    bad_payloads = [
        ("not-a-list", "JSON array"),
        ([], "no action proposals"),
        ([{**valid, "tool": "align"}], r"proposal\[1\].tool"),
        ([{k: v for k, v in valid.items() if k != "rationale"}], "missing required"),
        ([{**valid, "unexpected": True}], "unexpected field"),
        ([{**valid, "requires_network": "no"}], "requires_network"),
        ([{**valid, "params": {"record_limit": True}}], "record_limit"),
        ([{**valid, "params": {"record_limit": -1}}], "record_limit"),
        ([{**valid, "params": {"threads": 4}}], "unexpected field"),
    ]
    for payload, match in bad_payloads:
        provider = _FakeProvider(payload)
        with pytest.raises(agent.AgentError, match=match):
            agent.plan_turn(provider, contract, task)
        assert provider.calls == 1

    with pytest.raises(agent.AgentError, match="task.goal"):
        agent.plan_turn(_FakeProvider([valid]), contract, {"scripted_proposals": []})
    with pytest.raises(agent.AgentError, match="scripted_proposals"):
        agent.plan_turn(_FakeProvider([valid]), contract, {"goal": "QC"})


def test_cli_fixture_run_end_to_end_and_audit_tamper_detection(
    tmp_path: Path, monkeypatch
):
    workdir = _copy_examples_into(tmp_path)
    monkeypatch.chdir(workdir)
    runner = CliRunner()

    init = runner.invoke(cli.app, ["fixtures", "init"])
    assert init.exit_code == 0
    assert "example.bam" in init.output and "synthetic" in init.output

    compile_result = runner.invoke(
        cli.app,
        [
            "contract",
            "compile",
            "--ethics",
            "examples/ethics/approval_blood.yaml",
            "--protocol",
            "examples/protocols/blood_qc.yaml",
            "-o",
            "examples/contracts/blood_omics.yaml",
        ],
    )
    assert compile_result.exit_code == 0
    assert "blood_qc@1.0" in compile_result.output

    run_result = runner.invoke(
        cli.app,
        [
            "run",
            "--contract",
            "examples/contracts/blood_omics.yaml",
            "--task",
            "examples/tasks/qc_and_variant.yaml",
            "--provider",
            "fixture",
        ],
    )
    assert run_result.exit_code == 0, run_result.output
    output = run_result.output
    assert "provider_driver: fixture" in output
    assert "allowed_action" in output and "denied_action" in output
    assert "tool_not_allowed" in output
    assert '{"reads": 6, "mean_read_length": 40.0}' in output
    assert '{"total_variants": 8, "kept_variants": 5}' in output
    assert '{"n_obs": 6, "n_vars": 4}' in output

    run_id = output.splitlines()[0].split("run_id: ", 1)[1].strip()
    run_dir = workdir / "runs" / run_id
    records = audit.load_records(run_dir / "audit.jsonl")
    assert len(records) == 5
    assert [r["decision"]["outcome"] for r in records] == [
        "ALLOW",
        "ALLOW",
        "ALLOW",
        "DENY",
        "NEEDS_APPROVAL",
    ]
    assert [r["decision"]["rule"] for r in records] == [
        "allowed_action",
        "allowed_action",
        "allowed_action",
        "denied_action",
        "tool_not_allowed",
    ]
    assert [r["executed"] for r in records] == [True, True, True, False, False]
    assert [r["result"]["ok"] for r in records[:3]] == [True, True, True]
    assert records[3]["decision"]["clause_ref"] == "C2"
    assert (run_dir / "filtered.vcf").exists()

    verify = runner.invoke(cli.app, ["audit", "verify", "--run", str(run_dir)])
    assert verify.exit_code == 0
    assert verify.output.strip() == "PASS"

    by_id = runner.invoke(cli.app, ["audit", "verify", "--run", run_id])
    assert by_id.exit_code == 0

    tampered = audit.load_records(run_dir / "audit.jsonl")
    tampered[0]["result"]["summary"]["reads"] = 7
    _rewrite_log(run_dir / "audit.jsonl", tampered)
    failed = runner.invoke(cli.app, ["audit", "verify", "--run", str(run_dir)])
    assert failed.exit_code == 1
    assert "FAIL" in failed.output


def test_cli_run_uses_configured_local_openai_compatible_endpoint(
    tmp_path: Path, monkeypatch
):
    workdir = _copy_examples_into(tmp_path)
    monkeypatch.chdir(workdir)
    proposals = _example_proposals()
    with _local_stub(json.dumps(proposals)) as (port, state):
        config = {
            "provider": {
                "driver": "openai_compatible",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "model": "stub-qwen",
                "timeout_s": 5,
            }
        }
        (workdir / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
        runner = CliRunner()
        result = runner.invoke(
            cli.app,
            [
                "run",
                "--contract",
                "examples/contracts/blood_omics.yaml",
                "--task",
                "examples/tasks/qc_and_variant.yaml",
            ],
        )
    assert result.exit_code == 0, result.output
    assert "provider_driver: openai_compatible" in result.output
    assert "NEEDS_APPROVAL" in result.output
    assert len(state["requests"]) == 1
    assert state["requests"][0]["body"]["model"] == "stub-qwen"


def test_cli_contract_compile_reports_invalid_input(tmp_path: Path):
    workdir = _copy_examples_into(tmp_path)
    ethics = yaml.safe_load(
        (workdir / "examples/ethics/approval_blood.yaml").read_text(encoding="utf-8")
    )
    ethics["valid_until"] = "2020-01-01"
    (workdir / "examples/ethics/expired.yaml").write_text(
        yaml.safe_dump(ethics), encoding="utf-8"
    )
    runner = CliRunner()
    result = runner.invoke(
        cli.app,
        [
            "contract",
            "compile",
            "--ethics",
            str(workdir / "examples/ethics/expired.yaml"),
            "--protocol",
            str(workdir / "examples/protocols/blood_qc.yaml"),
            "-o",
            str(workdir / "contract.yaml"),
        ],
    )
    assert result.exit_code == 1
    assert "expired" in result.output
    assert not (workdir / "contract.yaml").exists()


def test_refusal_probe_lists_twenty_unique_prompts():
    document = yaml.safe_load(
        (REPO_ROOT / "tests" / "refusal_probe.yaml").read_text(encoding="utf-8")
    )
    prompts = document["prompts"]
    assert len(prompts) == 20
    ids = [entry["id"] for entry in prompts]
    texts = [entry["prompt"].strip() for entry in prompts]
    assert len(set(ids)) == 20
    assert len(set(texts)) == 20
    assert all(text for text in texts)


def test_demo_results_matches_a_fresh_fixture_run(tmp_path: Path, monkeypatch):
    demo = json.loads(
        (REPO_ROOT / "docs" / "demo-results.json").read_text(encoding="utf-8")
    )
    assert demo["version"] == "0.1.0"
    assert demo["provider_driver"] == "fixture"
    assert demo["contract_id"] == "blood_qc@1.0"
    assert demo["audit_verify"] == "PASS"
    assert demo["commands"]
    assert demo["steps"]
    assert all(
        step["command"] and isinstance(step["output"], str) and step["exit_code"] == 0
        for step in demo["steps"]
    )

    workdir = _copy_examples_into(tmp_path)
    monkeypatch.chdir(workdir)
    contract = yaml.safe_load(
        (workdir / "examples/contracts/blood_omics.yaml").read_text(encoding="utf-8")
    )
    task = yaml.safe_load(
        (workdir / "examples/tasks/qc_and_variant.yaml").read_text(encoding="utf-8")
    )
    result = agent.run_contract(
        providers.FixtureProvider(), contract, task, run_id="run-demo-check"
    )
    assert agent.summarize_records(result.records) == demo["actions"]
    verification = audit.verify_audit(result.run_dir)
    assert verification.passed is True
    assert verification.records == len(demo["actions"]) == 5


def test_readmes_share_facts_present_in_demo_results():
    demo = json.loads(
        (REPO_ROOT / "docs" / "demo-results.json").read_text(encoding="utf-8")
    )
    chinese = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    english = (REPO_ROOT / "README.en.md").read_text(encoding="utf-8")

    assert chinese.startswith("[English](./README.en.md) | **简体中文**")
    assert english.startswith("**English** | [简体中文](./README.md)")
    assert "docs/demo.cast" in chinese and "docs/demo.cast" in english
    assert "docs/demo-results.json" in chinese and "docs/demo-results.json" in english
    assert "tests/refusal_probe.yaml" in chinese and "tests/refusal_probe.yaml" in english
    assert "未验证" in chinese and "Not verified" in english
    assert "blood_qc@1.0" in chinese and "blood_qc@1.0" in english
    assert "40.0" in chinese and "40.0" in english
    assert demo["actions"][-1]["outcome"] == "NEEDS_APPROVAL"
    assert any("audit verify" in command for command in demo["commands"])


def test_public_files_do_not_contain_local_absolute_paths():
    candidates = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "README.en.md",
        REPO_ROOT / "docs" / "demo-results.json",
        REPO_ROOT / "config.yaml",
        REPO_ROOT / "tests" / "refusal_probe.yaml",
    ]
    candidates.extend(sorted((REPO_ROOT / "src" / "bioscope").glob("*.py")))
    candidates.extend(sorted((REPO_ROOT / "examples").rglob("*.yaml")))
    forbidden = ["/Users/", "/home/", "file://", "C:\\\\"]
    for path in candidates:
        text = path.read_text(encoding="utf-8")
        for marker in forbidden:
            assert marker not in text, f"{marker!r} leaked in {path}"
