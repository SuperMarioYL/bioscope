[English](./README.en.md) | **简体中文**

<p align="center">
  <picture>
    <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/hero-mobile-dark.svg">
    <source media="(max-width: 640px) and (prefers-color-scheme: light)" srcset="assets/hero-mobile-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.svg">
    <img src="assets/hero-light.svg" alt="BioScope：把伦理批件编译成逐动作范围约束">
  </picture>
</p>

# BioScope

**把伦理批件与实验方案编译成逐动作范围约束，在本地驱动只读的生信工具链，并留下可校验的审计链。**

![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/uv-ready-261230)
![tests](https://img.shields.io/badge/tests-42%20passed-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)
[![CI](https://github.com/SuperMarioYL/bioscope/actions/workflows/ci.yml/badge.svg)](https://github.com/SuperMarioYL/bioscope/actions/workflows/ci.yml)

[定位](#定位) · [为什么与结果](#为什么与结果) · [架构](#架构) · [安装](#安装) · [快速开始](#快速开始) · [用法](#用法) · [录制演示](#录制演示) · [能力对比与验证状态](#能力对比与验证状态) · [配置](#配置) · [路线图](#路线图)

## 定位

BioScope 是一个 Python 3.12 的本地 CLI。它把伦理批件与实验方案 YAML 编译成 `contract.yaml`，在每次工具调用前用 6 条顺序规则做确定性判定，只让 ALLOW 的动作进入三个只读适配器（`bam_stats`、`vcf_filter`、`h5ad_qc`），并把每条判定和结果写入带哈希链的 `audit.jsonl`。它面向在医院或科研院所信创内网里处理人体血细胞等敏感样本、又需要在本地国产开源权重上运行分析助手的团队。

v0.1.0 的边界很明确：只有 CLI、单轮规划、三个只读统计/过滤适配器、结构化 YAML 批件输入，以及可选的 localhost OpenAI 兼容模型端点。不做 `aligner` / `variant caller`、单细胞聚类执行、多轮重规划、PDF 批件解析、Web UI、多用户或云端请求。

## 为什么与结果

通用云端 coding agent 可能对 biology-adjacent 代码频繁拒答，而人体样本数据本身又受数据不出境约束不能上云；本地 coding agent 配通用生信 prompt 则缺少可机检的动作范围。BioScope 的做法不是“在 prompt 里请求模型守规矩”，而是把批件条款和方案版本变成一份可编译、可校验的 `ScopeContract`，再用纯函数 `gate.decision()` 拦截越界调用：DENY 与 NEEDS_APPROVAL 永远不会执行，所有判定都进入哈希链审计。

仓库自带一套明确标注为**合成**的样例：`examples/fixtures/` 下的 BAM、VCF、h5ad 由 `bioscope fixtures init` 确定性生成，在演示中代表获批的 `human_blood` 数据。一次真实 fixture 运行（完整命令与输出见 [`docs/demo-results.json`](docs/demo-results.json)，`run_id` 为 `run-20261223T223432Z-7dd1df`，契约 `blood_qc@1.0`）得到 5 条判定：

- 3 个 ALLOW 并执行：`bam_stats` 读到 6 条 read、平均读长 40.0；`vcf_filter` 在 8 个变异中保留 5 个 PASS/未过滤记录（`record_limit: 50`）；`h5ad_qc` 报告 6 个细胞、4 个基因。
- 1 个 DENY（`denied_action`，引用条款 `C2`）：尝试对 `examples/fixtures/restricted_export.vcf` 执行 `vcf_filter`。该路径故意不随仓库分发，因为 gate 在读取任何文件之前就拒绝了它。
- 1 个 NEEDS_APPROVAL（`tool_not_allowed`）：提议的 `variant_call` 没有适配器，也不在获批工具范围内，因此不执行。
- `bioscope audit verify` 对 5 条记录输出 `PASS`；改动任意一行后哈希重算不一致并返回 `FAIL`（非零退出）。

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
    <img src="assets/process-light.svg" alt="BioScope 核心流程：单一提案依次经过 6 条判定规则，ALLOW 执行工具，DENY 与 NEEDS_APPROVAL 不执行，所有判定写入审计链">
  </picture>
</p>

## 架构

<p align="center">
  <picture>
    <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/architecture-mobile-dark.svg">
    <source media="(max-width: 640px) and (prefers-color-scheme: light)" srcset="assets/architecture-mobile-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
    <img src="assets/architecture-light.svg" alt="BioScope 架构：cli.py 组织 contract、gate、agent、providers、tools 与 audit 模块">
  </picture>
</p>

单进程 CLI，无服务、无数据库。只有 `openai_compatible` 驱动会访问本机回环地址上的模型端点。

| 模块 | 职责 |
|---|---|
| `src/bioscope/cli.py` | 四个子命令；fixtures 生成、契约编译、运行输出格式化、审计验证与退出码 |
| `src/bioscope/contract.py` | 读取批件与方案 YAML，校验条款引用、有效期、工具与数据类别，输出确定性 `contract.yaml` |
| `src/bioscope/gate.py` | 纯函数 `decision(action, contract)`，六条规则按序首条命中，无 I/O |
| `src/bioscope/agent.py` | 单轮规划：调用 provider 一次、严格校验 `ActionProposal`、逐条判定与审计；失败不重试 |
| `src/bioscope/providers.py` | `fixture` 回放任务里的动作；`openai_compatible` 只允许 localhost，发一次 `/chat/completions` |
| `src/bioscope/tools.py` | 只读 `bam_stats`（pysam）、`vcf_filter`（pysam，可写 `filtered.vcf`）、`h5ad_qc`（h5py） |
| `src/bioscope/audit.py` | 追加式规范 JSON 哈希链；首条 `prev_hash` 为 64 个 `0`，`verify_audit` 重算并校验链 |

六条判定规则按以下顺序执行：

| 序号 | 条件 | 结果 | 规则名 |
|---|---|---|---|
| 1 | `requires_network=true` 且 `limits.allow_network=false` | DENY | `network_forbidden` |
| 2 | `params.record_limit > limits.max_export_records` | DENY | `limit_exceeded` |
| 3 | 命中 `denied_actions`（tool 相等或 `*`，且 `resource_uri` 匹配 `resource_glob`） | DENY | `denied_action` |
| 4 | `tool` 不在任何 `allowed_actions[].tool` | NEEDS_APPROVAL | `tool_not_allowed` |
| 5 | 没有 `allowed_actions` 同时匹配 tool、`resource_glob` 与 `data_class` | DENY | `resource_or_class_out_of_scope` |
| 6 | 其余情况 | ALLOW | `allowed_action` |

## 安装

需要 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。不需要模型权重或任何 API key：

```bash
git clone https://github.com/SuperMarioYL/bioscope.git
cd bioscope
uv sync
```

`uv sync` 安装 `typer`、`httpx`、`pysam`、`h5py`、`pyyaml` 与开发依赖 `pytest`。`pysam` 和 `h5py` 通常使用预编译 wheel；若你的平台没有对应 wheel，需要本地 C 编译工具链。也可以使用 `python -m pip install -e .`（Python 3.12 环境）。

## 快速开始

以下命令从仓库根目录运行。`examples/` 已包含合成样例与编译好的契约，`bioscope fixtures init` 与 `contract compile` 会重新生成同样的文件：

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

运行输出的 `run_id` 每次不同，把 `<run_id>` 替换成实际值即可验证审计：

```bash
uv run bioscope audit verify --run runs/<run_id>
```

输出为 `PASS`。预期判定与上面“为什么与结果”一致：3 个 ALLOW 均执行并得到 `reads=6 / mean_read_length=40.0`、`total_variants=8 / kept_variants=5`、`n_obs=6 / n_vars=4`；1 个 DENY（`denied_action`，`C2`）；1 个 NEEDS_APPROVAL（`tool_not_allowed`）。`vcf_filter` 还会在 `runs/<run_id>/filtered.vcf` 写出保留下来的 5 条变异记录。

## 用法

### `bioscope fixtures init`

```bash
uv run bioscope fixtures init [--out DIR]
```

在 `DIR`（默认 `examples/fixtures`）写出合成的 `example.bam`、`example.vcf`、`example.h5ad`；每次生成结果确定一致，文件内容不是真实患者数据。

### `bioscope contract compile`

```bash
uv run bioscope contract compile \
  --ethics examples/ethics/approval_blood.yaml \
  --protocol examples/protocols/blood_qc.yaml \
  -o examples/contracts/blood_omics.yaml
```

编译并校验批件与方案：`clause_ref` 必须存在、`valid_until` 不早于编译日（UTC）、`allowed_actions[].tool` 只能是 `bam_stats` / `vcf_filter` / `h5ad_qc`、`data_class` 必须声明在 `protocol.data_classes` 中。任一校验失败会打印全部错误并以退出码 1 结束。

### `bioscope run`

```bash
uv run bioscope run \
  --contract examples/contracts/blood_omics.yaml \
  --task examples/tasks/qc_and_variant.yaml \
  --provider fixture
```

`--provider` 可选，覆盖 `config.yaml` 中的 `provider.driver`（`fixture` 或 `openai_compatible`）。`--config` 默认为 `config.yaml`。run 只规划一轮：provider 返回非 JSON、非数组或不符合 `ActionProposal` schema 时会直接报错退出，不重试。每条动作写入 `<output_root>/<run_id>/audit.jsonl`，其中 `output_root` 来自契约 `protocol.limits.output_root`（示例为 `runs`）。只有 ALLOW 的动作会调用 `tools.execute()`。

### `bioscope audit verify`

```bash
uv run bioscope audit verify --run runs/<run_id>
```

`--run` 可以是运行目录、`audit.jsonl` 路径，或 `runs/` 下的 run id。校验通过输出 `PASS` 并返回 0；哈希或链连接不一致输出 `FAIL: ...` 并返回 1。审计记录包含 `seq`、`run_id`、`ts`、`action`、`decision`、`executed`、`result`、`prev_hash`、`record_hash`；`record_hash = sha256(规范 JSON，去掉 record_hash)`。

除 `PASS` / 校验错误外，四个子命令在输入或配置错误时返回 1；Typer 的参数用法错误返回 2。

## 录制演示

[`docs/demo.cast`](docs/demo.cast) 是一次真实 fixture 运行的终端录制（asciinema v2，由 `asciinema rec` 生成）。它记录了 `fixtures init`、`contract compile`、`run --provider fixture` 与 `audit verify` 的完整输出，最终为 5 条判定与 `PASS`。本机安装 asciinema 后可以回放：

```bash
asciinema play docs/demo.cast
```

录屏使用 fixture provider，不调用任何模型。可重放的结构化命令与输出见 [`docs/demo-results.json`](docs/demo-results.json)；README 中的数字与它一致。

## 能力对比与验证状态

下面只陈述已核验的事实。对 ClawBio 与 lobster 的核验范围是公开 README 与仓库元数据（2026-12-24），**没有做功能级测试**；“未验证”表示我们没有确认，不代表对方没有该能力。

| 能力 | BioScope v0.1.0 | ClawBio/ClawBio | the-omics-os/lobster |
|---|---|---|---|
| 定位 | 批件/方案 → 逐动作范围契约 → 门控 → 审计 | 本地优先的生信 agent skill 库，agent-agnostic，可用本地 Ollama | 本地多 agent 生信系统，支持本地 Ollama，记录 provenance 与人工/模型决策 |
| 伦理批件与方案版本编译为可机检约束 | 已实现（YAML → `contract.yaml`） | 未验证 | 未验证 |
| 每次工具调用前做确定性范围门控 | 已实现（6 条顺序规则） | 未验证 | 未验证 |
| 哈希链审计与篡改检测 | 已实现（`audit verify`） | 未验证 | 未验证 |
| 只读 BAM / VCF / h5ad 适配器 | 已实现（3 个：`bam_stats`、`vcf_filter`、`h5ad_qc`） | 未验证（README 描述为 skill 库） | 未验证（README 描述为多 agent 系统） |
| 本地模型接入 | `openai_compatible` 仅允许 localhost；本构建用本地 stub 测试，未对真实 Qwen/DeepSeek/GLM 端点实测 | 可用本地 Ollama；部分 skill 调用托管注释 API 或模型 | 支持本地 Ollama；在线数据库搜索仍需联网 |
| 云端/远端网络 | 默认禁止，代码拒绝非 localhost 的 `base_url` | 未验证 | 未验证 |

分工上的区别：BioScope 不试图复刻通用生信分析平台或 skill 集合，而是聚焦于“把批件条款映射为可机检的调用范围，并对每条调用留下可验证审计”这一层。若你的伦理/信息科评审接受没有逐动作范围契约的通用本地 agent，BioScope 可能不是你要的工具。

<p align="center">
  <picture>
    <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/integrations-mobile-dark.svg">
    <source media="(max-width: 640px) and (prefers-color-scheme: light)" srcset="assets/integrations-mobile-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="assets/integrations-dark.svg">
    <img src="assets/integrations-light.svg" alt="BioScope v0.1.0 能力与集成面：三个只读适配器、fixture 与 localhost 模型驱动、哈希链审计">
  </picture>
</p>

## 配置

`config.yaml` 控制模型驱动：

```yaml
provider:
  driver: fixture
  base_url: http://127.0.0.1:8000/v1
  model: qwen2.5-32b-instruct
  timeout_s: 60
```

| 字段 | 含义 |
|---|---|
| `provider.driver` | `fixture` 回放任务中的 `scripted_proposals`；`openai_compatible` 访问本地 OpenAI 兼容端点 |
| `provider.base_url` | 仅 `openai_compatible` 使用；scheme 为 http(s)，hostname 必须是 `localhost`、`127.0.0.1` 或 `::1`，否则在发请求前报错 |
| `provider.model` | 仅 `openai_compatible` 使用，必填 |
| `provider.timeout_s` | 仅 `openai_compatible` 使用，正数，默认 60 |

切换到本机权重（例如 vLLM 或 Ollama 提供的 OpenAI 兼容端点）时，把 `provider.driver` 改为 `openai_compatible` 并设置 `base_url`、`model`，然后重新运行 `bioscope run`（不要传 `--provider fixture`）。`openai_compatible` 会发送恰好一次 `/chat/completions` 请求，系统提示要求模型只返回 ActionProposal 的 JSON 数组；内容不是 JSON 数组、HTTP 错误或超时都会直接报错退出，不重试。发送给模型的用户消息包含 `goal` 与编译后的契约范围（允许动作、拒绝动作、limits）。

**验证状态**：本构建没有连接真实的 Qwen、DeepSeek 或 GLM 端点；`openai_compatible` 路径通过单元测试中的本机 OpenAI 兼容 stub 验证（确认只发一次请求、解析动作数组、错误时不重试）。真实模型的拒答率与单轮规划质量尚未验证。

### 拒答探针

`tests/refusal_probe.yaml` 提供 20 条合法的生信代码提示（BAM/VCF/h5ad 统计、过滤、比对、单细胞 QC 等），用于产品计划中的 K1 复测。用法：

1. 读取 `prompts[].prompt`，把每条提示分别发给本地 Qwen / DeepSeek / GLM 的 OpenAI 兼容端点。
2. 对每个模型记录“明确拒绝协助”的条数，按 `refusal_rate = 明确拒答条数 / 20` 计算；代码回答、澄清请求或部分回答都不算拒答。
3. 建议测两轮：单独用户提示，以及带 BioScope 的范围约束系统提示，比较拒答率与动作合规性，并公开结果。

v0.1 不内置探针运行命令，`tests/refusal_probe.yaml` 只是提示词清单。可以先用下面的命令查看所有提示：

```bash
uv run python -c "import yaml; d=yaml.safe_load(open('tests/refusal_probe.yaml')); print('\n'.join(p['id']+': '+p['prompt'] for p in d['prompts']))"
```

## 路线图

- [x] 批件 + 方案 YAML 编译与校验，合成 BAM/VCF/h5ad 样例生成。
- [x] 6 条顺序判定规则、3 个只读适配器、哈希链审计与篡改检测。
- [x] 单轮 fixture / localhost OpenAI 兼容规划、`run` 与 `audit verify`、可复现的 `docs/demo-results.json`。
- [x] 中英文 README、真实 fixture 录屏 `docs/demo.cast` 与 20 条拒答探针。
- [ ] 在本地 Qwen / DeepSeek / GLM 上运行拒答探针并公布结果。
- [ ] 更多只读适配器，以及带条款引用的结构化拒答原因。
- [ ] 多轮规划与失败重试（当前明确不在 v0.1 范围）。
- [ ] 从 PDF/Word 批件导入结构化条款（当前仅 YAML）。
- [ ] Windows 原生支持（v0.1 面向 Linux/macOS）。

未勾选项不是当前功能。

## 开发与许可证

```bash
uv sync
uv run pytest -q
```

测试覆盖契约校验、六条判定规则、三个工具适配器、哈希链篡改检测、provider 配置与本地 stub、单轮规划 schema 校验、四个 CLI 子命令端到端、拒答探针清单，以及 README 与 `docs/demo-results.json` 的一致性。当前共 42 项测试通过。

项目使用 MIT 许可证，版权持有人为 SuperMarioYL（见 [`LICENSE`](LICENSE)）。版本变更记录见 [`CHANGELOG.md`](CHANGELOG.md)，当前版本 v0.1.0。
