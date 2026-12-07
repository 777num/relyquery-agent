# RelyQuery Agent

**将自然语言问题转换为 SQLite 查询，并明确区分查询成功、业务数据缺失与工具执行失败。**

[![CI](https://github.com/777num/relyquery-agent/actions/workflows/ci.yaml/badge.svg)](https://github.com/777num/relyquery-agent/actions/workflows/ci.yaml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[快速开始](#快速开始) · [工作原理](#工作原理) · [接入真实模型](#接入真实模型) · [验证与评测](#验证与评测) · [代码与文档](#代码与文档)

RelyQuery Agent 是一个基于 LangGraph 的数据查询 Agent。主图选择指标解释或数据查询工具，SQL 子图完成 SQL 生成、校验和执行，工具策略层决定结果能否继续用于回答。

例如，询问“按已交付订单口径统计总销售额，并解释口径”，Agent 可以先查指标定义，再执行 SQLite 查询并返回金额与统计范围。询问数据库中不存在的产品库存时，系统会明确返回业务失败。

项目基于 [eosho/langchain_data_agent](https://github.com/eosho/langchain_data_agent) 的 SQL 能力扩展，重点实现工具调用与失败处理，详见[上游与许可](#上游与许可)。

## 核心能力

- **识别 SQL 的“假成功”**：通过 SQLGlot 语法树追踪实际业务表来源，覆盖 CTE、别名和子查询；常量查询或未被使用的 CTE 不能冒充业务查询结果。
- **统一工具结果**：`ToolResult` 区分成功、业务失败与执行错误，包含 12 类错误码；跨轮保留未解决的失败，避免后续工具成功掩盖已有错误。
- **按错误类型恢复**：仅对确认只读的 SQLite 瞬时错误重试原 SQL 一次；权限、业务来源和确定性 SQL 错误分别处理。
- **约束执行成本**：分别限制工具调用、主图步数、SQL 子图步数及真实模型请求数；输出工具参数、调用 ID、SQL、结果与错误传播过程，便于复现和排查。

## 快速开始

需要 Git、Python 3.12 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。下面的离线示例无需 API Key 或外部数据库。

```shell
git clone https://github.com/777num/relyquery-agent.git
cd relyquery-agent
uv sync --frozen --extra dev --python 3.12 --link-mode copy
uv run --frozen --extra dev python -X utf8 -B main.py --mock --scenario success
```

> Mock 模式只预设模型输出；工具调用、SQL 校验、SQLite 执行及错误处理仍走真实代码。它适合复现执行流程，不能用来衡量模型理解能力。

### 成功示例：查询销售额

默认问题是“按已交付订单口径统计总销售额，并解释口径”。终端会打印完整工具轨迹，以下摘录来自离线示例的实际输出：

```text
LLM → get_metric_definition (id=metric-1)
  指标口径：仅统计已交付订单的 total_amount 合计，不包含其他订单状态。
LLM → query_sales_data (id=query-1)
  SQL：SELECT ROUND(SUM(total_amount), 2) AS delivered_sales FROM orders WHERE status = 'delivered' LIMIT 10000
  业务来源：['orders']
  数据库结果：[[31377.76]]
工具调用数：2
最终回答：已交付订单销售额为 31377.76。口径：仅统计已交付订单的 total_amount 合计，不包含其他订单状态。
```

成功时退出码为 **0**。数据来自仓库内的 [sample_sales.json](data/sample_sales.json)，运行时载入 SQLite，包含 208 条订单；金额从查询结果取得，源数据没有注明币种。

### 失败示例：数据库缺少所需数据

```shell
uv run --frozen --extra dev python -X utf8 -B main.py --mock --scenario failure
```

这个场景询问产品库存，预设模型生成的 SQL 可以执行，却没有读取业务表。工具策略层会阻止它被当作查询成功。实际输出摘录：

```text
  ok=False outcome=business_failure error_code=NO_BUSINESS_DATA_SOURCE attempts=1
  SQL：SELECT NULL AS unavailable WHERE 0 LIMIT 10000
  业务来源：[]
错误传播：ToolResult → ToolMessage → State.error=NO_BUSINESS_DATA_SOURCE → 结束
最终回答：未能从当前数据库取得所需业务数据，无法给出可靠结果。
```

失败示例退出码为 **1**，表示预期的业务拒绝。加 `--quiet` 可只显示最终回答；更多参数见[演示指南](docs/demo.md)。

## 工作原理

```mermaid
flowchart TD
    Q[自然语言问题] --> M[主图：模型决策]
    M -->|查询指标口径| D[get_metric_definition]
    D --> T[ToolResult / ToolMessage]
    M -->|查询业务数据| S[SQL 子图：生成 → 校验 → 执行]
    S <--> DB[(SQLite)]
    S --> P[Tool Policy：业务来源校验、错误分类、受控重试]
    P --> T
    T -->|继续处理| M
    T -->|终止性失败| F[明确失败原因]
    M -->|无需继续调用工具| A[最终回答]
```

主图管理工具决策与跨轮状态，SQL 子图处理 NL2SQL；`Tool Policy` 将 SQL 结果转换为统一的工具结果。即使 SQL 执行成功，也要经过业务来源校验后才能用于回答。

成功示例中的“先解释口径，再查询”是可复现路径，真实模型会根据问题选择工具。详细状态、路由和预算设计见[架构说明](docs/architecture.md)。

## 接入真实模型

支持 DeepSeek、OpenAI 与 Azure OpenAI 适配。以 DeepSeek 为例，在项目根目录创建 `.env`，填写：

```dotenv
DEEPSEEK_API_KEY=your_api_key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
```

然后运行：

```shell
uv run --frozen --extra dev python -X utf8 -B main.py --real --provider deepseek --question "按已交付订单口径统计总销售额，并解释口径。"
```

真实模式会调用付费 API；`.env` 已加入 Git 忽略。主图与 SQL 子图模型可分别通过 `RELIABLE_PLANNER_MODEL` 和 `RELIABLE_SQL_MODEL` 配置，完整变量见 [.env.example](.env.example)，运行方式见[演示指南](docs/demo.md)。

## 验证与评测

已有离线验收记录为 **87 项测试通过**，覆盖工具参数与结果契约、失败状态传播、业务表来源分析、只读重试、执行预算、模型适配和 CLI 退出码。这些测试验证程序行为，不代表真实模型的任务成功率。

```shell
uv run --frozen --extra dev python -X utf8 -B -m pytest -q -p no:cov -p no:cacheprovider -o addopts= tests
```

[CI](.github/workflows/ci.yaml) 在 Windows / Python 3.12 上执行离线回归和主线 Ruff 检查。上述命令不启用全仓覆盖率门槛；上游遗留代码的全仓 lint 单独记录，不作为主线检查结果。

真实模型评测将两个维度分别计分：

| 维度 | 检查内容 |
| --- | --- |
| 任务正确性 | 查询金额、统计口径或业务拒绝是否正确 |
| 执行路径效率 | 工具选择与调用顺序是否符合要求，是否存在多余调用 |

历史小样本按任务正确性与执行路径效率分别评估，结果与局限见[回归与评测](docs/evaluation.md)及[历史评测记录](docs/history/RELIABLE_EVALUATION.md)。

## 代码与文档

建议从 `main.py` → `app.py` → 主图 → SQL 子图 → 工具策略层阅读。

| 入口 | 职责 |
| --- | --- |
| [main.py](main.py) / [app.py](src/data_agent/app.py) | CLI 参数、运行依赖和结果展示 |
| [main_graph/](src/data_agent/main_graph/) | 工具决策、状态流转和 `ToolResult` 契约 |
| [sql_graph/](src/data_agent/sql_graph/) | SQL 生成、校验、执行与业务表来源分析 |
| [tool_policy.py](src/data_agent/main_graph/tool_policy.py) | 错误分类、只读重试与结果适配 |
| [runtime/](src/data_agent/runtime/) | SQLite 样例库、Mock / 真实模型、输出与预算 |
| [evaluation/](src/data_agent/evaluation/) / [tests/](tests/) | 评测检查与离线回归 |

- [演示指南](docs/demo.md)：运行参数、成功与失败场景。
- [架构说明](docs/architecture.md)：主图、SQL 子图、工具结果和执行预算。
- [调试指南](docs/debugging.md)：阅读顺序和关键断点。
- [回归与评测](docs/evaluation.md)：测试范围、评分口径和历史证据。
- [目录说明](docs/layout.md)：当前代码、上游材料与历史文档的位置。

## 适用范围

- 当前主线围绕本地 SQLite 销售数据。业务表来源校验能排除部分假成功，但不能保证 SQL 的统计口径或答案语义一定正确。
- 真实服务端验证记录来自 DeepSeek；OpenAI / Azure 的离线适配测试不等于对应服务端验收。
- 远端数据库、可选可视化能力保留自上游，未纳入当前主线的端到端验收。生产并发、安全隔离和长期模型稳定性也不在现有测试的证明范围内。

## 上游与许可

本项目基于 [eosho/langchain_data_agent](https://github.com/eosho/langchain_data_agent) 开发，遵循 [MIT License](LICENSE)，保留原作者 `Copyright (c) 2025 Ernest Oshokoya`。

- **复用并整理的上游能力**：SQL 生成、校验、重试、执行与响应流程，以及模型配置和数据库连接能力。
- **本项目新增能力**：业务工具调用主图、结构化结果契约、跨轮失败追踪、业务来源校验、只读瞬时错误重试、执行预算、真实模型适配与评测流程。

原有学习路径保留在 [legacy/](src/data_agent/legacy/)，上游说明与图示保留在 [docs/upstream/](docs/upstream/)。

相关项目：[RelyAssist](https://github.com/777num/relyassist) · [TraceRCA](https://github.com/777num/TraceRCA)
