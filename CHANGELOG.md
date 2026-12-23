# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-24

First public release.

### Added

- m1_compile_scope_contract — compile an ethics approval and a protocol YAML
  into a per-action scope contract, validate clause references, expiry date,
  known tools and data classes, and generate synthetic fixtures.
- m2_gate_and_execute_tools — six ordered decision rules, read-only BAM/VCF/h5ad
  tool adapters, and a hash-chained audit log with tamper detection.
- m3_run_fixture_and_local_llm — single-turn `bioscope run` planning against a
  fixture or a local OpenAI-compatible endpoint, plus `bioscope audit verify`
  and the reproducible `docs/demo-results.json` record.
- m4_write_bilingual_docs — Chinese and English READMEs, a recorded demo and a
  refusal-probe prompt list.
- CLI subcommands `fixtures init`, `contract compile`, `run` and
  `audit verify`, with deterministic synthetic BAM/VCF/h5ad fixtures and a
  compiled example contract (`blood_qc@1.0`).
- Local `openai_compatible` provider (localhost only, single request, no
  retries) and fixture replay provider.
- Bilingual READMEs with light/dark and mobile SVG diagrams, `docs/demo.cast`
  recording, `docs/demo-results.json`, CI, release and demo-refresh workflows.
