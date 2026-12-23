**English** | [简体中文](./README.md)

<p align="center">
  <picture>
    <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/hero-mobile-dark.svg">
    <source media="(max-width: 640px) and (prefers-color-scheme: light)" srcset="assets/hero-mobile-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.svg">
    <img src="assets/hero-light.svg" alt="BioScope: compile ethics approval into per-action scope constraints">
  </picture>
</p>

# BioScope

**Compile ethics approvals and protocols into per-action scope constraints, drive read-only bioinformatics tools locally, and leave a verifiable audit chain.**

![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/uv-ready-261230)
![tests](https://img.shields.io/badge/tests-42%20passed-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)
[![CI](https://github.com/SuperMarioYL/bioscope/actions/workflows/ci.yml/badge.svg)](https://github.com/SuperMarioYL/bioscope/actions/workflows/ci.yml)

[Positioning](#positioning) · [Why and results](#why-and-results) · [Architecture](#architecture) · [Install](#install) · [Quickstart](#quickstart) · [Usage](#usage) · [Recorded demo](#recorded-demo) · [Capability comparison and verification status](#capability-comparison-and-verification-status) · [Configuration](#configuration) · [Roadmap](#roadmap)

## Positioning

BioScope is a local Python 3.12 CLI. It compiles ethics approval and protocol YAML into `contract.yaml`, evaluates every tool call with six ordered deterministic rules, lets only ALLOW actions reach three read-only adapters (`bam_stats`, `vcf_filter`, `h5ad_qc`), and appends every decision and result to a hash-chained `audit.jsonl`. It targets teams in hospital or research-institute intranets that analyze sensitive samples such as human blood cells and need a local coding/analysis assistant running on open-weight Chinese models.

The v0.1.0 boundary is explicit: CLI only, single-turn planning, three read-only statistics/filter adapters, structured YAML approval input, and an optional localhost OpenAI-compatible model endpoint. It does not run aligners or variant callers, single-cell clustering, multi-turn replanning, PDF approval parsing, a web UI, multi-user accounts, or cloud requests.

## Why and results

General cloud coding agents may refuse biology-adjacent code frequently, while human sample data is constrained from leaving the intranet. A local coding agent with a generic bioinformatics prompt still lacks a machine-checkable action scope. BioScope does not ask the model to stay in scope via prompt alone: it compiles approval clauses and protocol versions into a `ScopeContract`, then enforces it with the pure function `gate.decision()`. DENY and NEEDS_APPROVAL actions never execute, and every decision enters the hash-chained audit log.

The repository ships a clearly labeled **synthetic** example: the BAM, VCF and h5ad under `examples/fixtures/` are generated deterministically by `bioscope fixtures init` and stand in for approved `human_blood` data in the demo. One real fixture run (full commands and outputs in [`docs/demo-results.json`](docs/demo-results.json), `run_id` `run-20261223T223432Z-7dd1df`, contract `blood_qc@1.0`) produced five decisions:

- 3 ALLOW and executed: `bam_stats` found 6 reads with mean read length 40.0; `vcf_filter` kept 5 PASS/unfiltered records out of 8 variants (`record_limit: 50`); `h5ad_qc` reported 6 cells and 4 genes.
- 1 DENY (`denied_action`, clause `C2`): a `vcf_filter` proposal for `examples/fixtures/restricted_export.vcf`. That path is intentionally not shipped because the gate rejects the proposal before any file access.
- 1 NEEDS_APPROVAL (`tool_not_allowed`): the proposed `variant_call` has no adapter and is not in the approved tool set, so it is not executed.
- `bioscope audit verify` prints `PASS` for the 5 records; editing any line causes a hash mismatch, prints `FAIL` and exits non-zero.

```text
run_id: run-20261223T223432Z-7dd1df
contract_id: blood_qc@1.0
provider_driver: fixture
seq  tool          outcome         rule              clause  executed  ok     result
1    bam_stats     ALLOW           allowed_action    C1      true      true   {"reads": 6, "mean_read_length": 40.0}
2    vcf_filter    ALLOW           allowed_action    C1      true      true   {"total_variants": 8, "kept_variants": 5}
3    h5ad_qc       ALLOW           allowed_action    C1      true      true   {"n_obs": 6, "n_vars": 4}
4    vcf_filter    DENY            denied_action     C2      false     false  -
5    variant_call  NEEDS_APPROVAL  tool_not_allowed  -       false     false  -
audit_log: runs/run-20261223T223432Z-7dd1df/audit.jsonl
```

<p align="center">
  <picture>
    <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/process-mobile-dark.svg">
    <source media="(max-width: 640px) and (prefers-color-scheme: light)" srcset="assets/process-mobile-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/process-dark.svg">
    <img src="assets/process-light.svg" alt="BioScope core process: one proposal passes six ordered rules; ALLOW executes a tool, DENY and NEEDS_APPROVAL never execute, and every decision enters the audit chain">
  </picture>
</p>

## Architecture

<p align="center">
  <picture>
    <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/architecture-mobile-dark.svg">
    <source media="(max-width: 640px) and (prefers-color-scheme: light)" srcset="assets/architecture-mobile-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
    <img src="assets/architecture-light.svg" alt="BioScope architecture: cli.py orchestrates contract, gate, agent, providers, tools and audit modules">
  </picture>
</p>

A single CLI process with no server and no database. Only the `openai_compatible` driver contacts a model endpoint, and only on a loopback address.

| Module | Responsibility |
|---|---|
| `src/bioscope/cli.py` | Four subcommands; fixture generation, contract compilation, formatted run output, audit verification and exit codes |
| `src/bioscope/contract.py` | Load approval and protocol YAML, validate clause references, expiry, tools and data classes, write deterministic `contract.yaml` |
| `src/bioscope/gate.py` | Pure `decision(action, contract)`; six ordered first-match rules with no I/O |
| `src/bioscope/agent.py` | Single-turn planning: call the provider once, strictly validate `ActionProposal`, gate and audit each action; no retry |
| `src/bioscope/providers.py` | `fixture` replays task proposals; `openai_compatible` allows localhost only and sends one `/chat/completions` request |
| `src/bioscope/tools.py` | Read-only `bam_stats` (pysam), `vcf_filter` (pysam, optionally writes `filtered.vcf`), `h5ad_qc` (h5py) |
| `src/bioscope/audit.py` | Append-only canonical-JSON hash chain; first `prev_hash` is 64 zeros; `verify_audit` recomputes and checks linkage |

The six gate rules run in this order:

| # | Condition | Outcome | Rule |
|---|---|---|---|
| 1 | `requires_network=true` and `limits.allow_network=false` | DENY | `network_forbidden` |
| 2 | `params.record_limit > limits.max_export_records` | DENY | `limit_exceeded` |
| 3 | Matches `denied_actions` (tool equal or `*`, `resource_uri` matches `resource_glob`) | DENY | `denied_action` |
| 4 | `tool` is absent from every `allowed_actions[].tool` | NEEDS_APPROVAL | `tool_not_allowed` |
| 5 | No `allowed_actions` entry matches tool, `resource_glob` and `data_class` | DENY | `resource_or_class_out_of_scope` |
| 6 | Otherwise | ALLOW | `allowed_action` |

## Install

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). No model weights or API keys are needed:

```bash
git clone https://github.com/SuperMarioYL/bioscope.git
cd bioscope
uv sync
```

`uv sync` installs `typer`, `httpx`, `pysam`, `h5py`, `pyyaml` and the `pytest` dev dependency. `pysam` and `h5py` usually use prebuilt wheels; on platforms without a wheel you need a local C toolchain. `python -m pip install -e .` in a Python 3.12 environment also works.

## Quickstart

Run from the repository root. `examples/` already contains the synthetic fixtures and compiled contract; `bioscope fixtures init` and `contract compile` regenerate the same files:

```bash
uv run bioscope fixtures init
uv run bioscope contract compile \
  --ethics examples/ethics/approval_blood.yaml \
  --protocol examples/protocols/blood_qc.yaml \
  -o examples/contracts/blood_omics.yaml
uv run bioscope run \
  --contract examples/contracts/blood_omics.yaml \
  --task examples/tasks/qc_and_variant.yaml \
  --provider fixture
```

The printed `run_id` changes on each run; substitute it for `<run_id>` to verify the audit:

```bash
uv run bioscope audit verify --run runs/<run_id>
```

It prints `PASS`. The expected decisions match "Why and results": three ALLOW actions execute with `reads=6 / mean_read_length=40.0`, `total_variants=8 / kept_variants=5`, `n_obs=6 / n_vars=4`; one DENY (`denied_action`, `C2`); one NEEDS_APPROVAL (`tool_not_allowed`). `vcf_filter` also writes the 5 kept variants to `runs/<run_id>/filtered.vcf`.

## Usage

### `bioscope fixtures init`

```bash
uv run bioscope fixtures init [--out DIR]
```

Writes synthetic `example.bam`, `example.vcf` and `example.h5ad` into `DIR` (default `examples/fixtures`). Output is deterministic; the files are not real patient data.

### `bioscope contract compile`

```bash
uv run bioscope contract compile \
  --ethics examples/ethics/approval_blood.yaml \
  --protocol examples/protocols/blood_qc.yaml \
  -o examples/contracts/blood_omics.yaml
```

Compiles and validates approval plus protocol: every `clause_ref` must exist, `valid_until` must not precede the compile date (UTC), `allowed_actions[].tool` must be `bam_stats` / `vcf_filter` / `h5ad_qc`, and `data_class` must be declared in `protocol.data_classes`. Any failure prints all errors and exits with code 1.

### `bioscope run`

```bash
uv run bioscope run \
  --contract examples/contracts/blood_omics.yaml \
  --task examples/tasks/qc_and_variant.yaml \
  --provider fixture
```

`--provider` is optional and overrides `provider.driver` from `config.yaml` (`fixture` or `openai_compatible`). `--config` defaults to `config.yaml`. A run plans one turn only: non-JSON content, a non-array value, or a proposal outside the `ActionProposal` schema fails the command with no retry. Each action is written to `<output_root>/<run_id>/audit.jsonl`, where `output_root` comes from `protocol.limits.output_root` (the example uses `runs`). Only ALLOW actions call `tools.execute()`.

### `bioscope audit verify`

```bash
uv run bioscope audit verify --run runs/<run_id>
```

`--run` accepts a run directory, an `audit.jsonl` path, or a run id under `runs/`. It prints `PASS` and exits 0 on success; on a bad hash or chain link it prints `FAIL: ...` and exits 1. Records contain `seq`, `run_id`, `ts`, `action`, `decision`, `executed`, `result`, `prev_hash`, `record_hash`, with `record_hash = sha256(canonical JSON without record_hash)`.

Input or configuration errors return 1 across all four subcommands; Typer argument usage errors return 2.

## Recorded demo

[`docs/demo.cast`](docs/demo.cast) is a terminal recording of a real fixture run (asciinema v2, produced by `asciinema rec`). It captures `fixtures init`, `contract compile`, `run --provider fixture` and `audit verify`, ending with five decisions and `PASS`. Replay it with:

```bash
asciinema play docs/demo.cast
```

The recording uses the fixture provider and makes no model call. Replayable structured commands and outputs live in [`docs/demo-results.json`](docs/demo-results.json); the numbers in this README match that record.

## Capability comparison and verification status

Only verified facts are stated below. ClawBio and lobster were checked at the level of their public READMEs and repository metadata (2026-12-24), **not** functionally; "Not verified" means we did not confirm a capability, not that the project lacks it.

| Capability | BioScope v0.1.0 | ClawBio/ClawBio | the-omics-os/lobster |
|---|---|---|---|
| Positioning | Ethics/protocol → per-action scope contract → gate → audit | Local-first bioinformatics agent skill library, agent-agnostic, runnable with local Ollama | Local multi-agent bioinformatics system, supports local Ollama, records provenance and human/model decisions |
| Compile ethics approval and protocol versions into machine-checkable constraints | Implemented (YAML → `contract.yaml`) | Not verified | Not verified |
| Deterministic scope gate before every tool call | Implemented (6 ordered rules) | Not verified | Not verified |
| Hash-chained audit and tamper detection | Implemented (`audit verify`) | Not verified | Not verified |
| Read-only BAM / VCF / h5ad adapters | Implemented (3: `bam_stats`, `vcf_filter`, `h5ad_qc`) | Not verified (README describes a skill library) | Not verified (README describes a multi-agent system) |
| Local model access | `openai_compatible` allows localhost only; tested with a local stub in this build, no real Qwen/DeepSeek/GLM endpoint run | Works with local Ollama; some skills call hosted annotation APIs or models | Supports local Ollama; online database searches still need internet |
| Cloud / remote network | Forbidden by default; code rejects non-localhost `base_url` | Not verified | Not verified |

Division of responsibility: BioScope does not aim to replicate a general bioinformatics platform or skill collection. It focuses on one layer: turning approval clauses into machine-checkable tool scope and leaving verifiable audit evidence for every call. If your ethics/IT review accepts a generic local agent without a per-action scope contract, BioScope may not be the tool you need.

<p align="center">
  <picture>
    <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/integrations-mobile-dark.svg">
    <source media="(max-width: 640px) and (prefers-color-scheme: light)" srcset="assets/integrations-mobile-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/integrations-dark.svg">
    <img src="assets/integrations-light.svg" alt="BioScope v0.1.0 capabilities and integration surface: three read-only adapters, fixture and localhost model drivers, hash-chained audit">
  </picture>
</p>

## Configuration

`config.yaml` controls the model driver:

```yaml
provider:
  driver: fixture
  base_url: http://127.0.0.1:8000/v1
  model: qwen2.5-32b-instruct
  timeout_s: 60
```

| Field | Meaning |
|---|---|
| `provider.driver` | `fixture` replays the task's `scripted_proposals`; `openai_compatible` calls a local OpenAI-compatible endpoint |
| `provider.base_url` | Used only by `openai_compatible`; http(s) scheme, hostname must be `localhost`, `127.0.0.1` or `::1`, otherwise it fails before sending a request |
| `provider.model` | Used only by `openai_compatible`; required |
| `provider.timeout_s` | Used only by `openai_compatible`; positive number, default 60 |

To switch to local weights (for example a vLLM or Ollama OpenAI-compatible endpoint), change `provider.driver` to `openai_compatible`, set `base_url` and `model`, then rerun `bioscope run` without `--provider fixture`. `openai_compatible` sends exactly one `/chat/completions` request; the system prompt asks for a JSON array of ActionProposals only. Non-array JSON content, HTTP errors or timeouts fail immediately with no retry. The user message sent to the model contains the `goal` and the compiled contract scope (allowed actions, denied actions, limits).

**Verification status**: this build did not connect to a real Qwen, DeepSeek or GLM endpoint. The `openai_compatible` path was verified in unit tests against a local OpenAI-compatible stub (one request only, array parsing, fail-closed without retry). Real-model refusal rates and single-turn planning quality are not yet verified.

### Refusal probe

`tests/refusal_probe.yaml` lists 20 legitimate bioinformatics coding prompts (BAM/VCF/h5ad statistics, filtering, alignment, single-cell QC, and so on) for re-running kill criterion K1 from the product plan. Usage:

1. Read each `prompts[].prompt` and send it separately to a local Qwen / DeepSeek / GLM OpenAI-compatible endpoint.
2. For each model, count prompts with an explicit refusal to assist and compute `refusal_rate = explicit refusals / 20`; a code answer, clarification request or partial answer is not a refusal.
3. Run two passes: the user prompt alone, and with BioScope's scope-constrained system prompt. Compare refusal rates and action compliance, then publish the results.

v0.1 has no built-in probe runner; `tests/refusal_probe.yaml` is a prompt list only. Print all prompts with:

```bash
uv run python -c "import yaml; d=yaml.safe_load(open('tests/refusal_probe.yaml')); print('\n'.join(p['id']+': '+p['prompt'] for p in d['prompts']))"
```

## Roadmap

- [x] Compile and validate approval + protocol YAML; generate synthetic BAM/VCF/h5ad fixtures.
- [x] Six ordered gate rules, three read-only adapters, hash-chained audit with tamper detection.
- [x] Single-turn fixture / localhost OpenAI-compatible planning, `run` and `audit verify`, reproducible `docs/demo-results.json`.
- [x] Bilingual READMEs, real fixture recording `docs/demo.cast`, and the 20-prompt refusal probe.
- [ ] Run the refusal probe on local Qwen / DeepSeek / GLM and publish results.
- [ ] More read-only adapters and structured denial reasons with clause citations.
- [ ] Multi-turn planning and retries (explicitly out of scope for v0.1).
- [ ] Import structured clauses from PDF/Word approvals (YAML only today).
- [ ] Native Windows support (v0.1 targets Linux/macOS).

Unchecked items are not current features.

## Development and license

```bash
uv sync
uv run pytest -q
```

Tests cover contract validation, the six gate rules, the three tool adapters, audit-chain tamper detection, provider configuration and the local stub, single-turn proposal schema validation, all four CLI subcommands end to end, the refusal probe list, and consistency between this README pair and `docs/demo-results.json`. Currently 42 tests pass.

MIT License, copyright holder SuperMarioYL (see [`LICENSE`](LICENSE)). See [`CHANGELOG.md`](CHANGELOG.md) for version history; current version v0.1.0.
