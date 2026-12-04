# RelyQuery Agent

面向可靠数据查询的智能体系统。动态调用业务工具，复用并整理上游 SQL 子图，真实执行 SQLite 查询，对参数、执行、业务来源与预算失败作明确处理。

## 只沿这一条主线读

```text
main.py
  → data_agent/app.py                         启动和依赖组装
  → main_graph/graph.py → main_graph/nodes.py 主图调度和节点
  → main_graph/tools.py                      两个业务工具
  → sql_graph/graph.py → sql_graph/nodes.py   SQL 子图调度和节点
  → main_graph/tool_policy.py                 适配结果、分类错误
  → 主图继续选工具，或结束回答
```

主图和子图各有自己的 state.py。graph.py 只管组装、路由和生命周期；nodes.py 放节点实现。不要再找旧 reliable/、nl2sql.py 或旧 graph.py，它们已被正式迁移，不保留另一套实现。

```text
src/data_agent/
├── app.py             应用入口：先读 main 和 run_demo
├── main_graph/        主图、节点、状态、工具、工具策略和类型
├── sql_graph/         子图、SQL 节点、状态、结构化输出、Schema、校验与 AST
├── runtime/           数据库、Mock/真实模型、路径、显示
├── evaluation/        独立评测
├── shared/            共用配置类型和消息工具
└── legacy/            原意图路由、远端连接器与可选可视化
```

[架构](docs/architecture.md) · [代码阅读与 Debug 地图](docs/debugging.md) · [运行演示](docs/demo.md) · [评测与验证](docs/evaluation.md)

## 运行

Python 3.12。在项目根目录执行：

```powershell
uv sync --frozen --extra dev --link-mode copy
.\.venv\Scripts\python.exe -X utf8 -B main.py --mock --scenario success
.\.venv\Scripts\python.exe -X utf8 -B main.py --mock --scenario failure
.\.venv\Scripts\python.exe -X utf8 -B -m pytest -q -p no:cov -p no:cacheprovider -o addopts= tests
```

失败 Demo 的退出码 1 属于预期。Windows 如遇共享临时目录权限问题，为 --basetemp 指定一个新的专属临时目录。不要指定业务数据目录。

样例文件 data/sample_sales.json 来自原仓库，包含 customers/orders；runtime/database.py 只装载 208 条 orders。SQLite 真实查询已交付金额 31377.76、全部金额 47915.95。金额不写入 Prompt 或业务工具，未推断币种。

Mock 仅预设模型输出，不模拟工具和数据库结果。真实模型方式为 --real --provider deepseek，会产生 API 费用；根据 .env.example 在本机配置 .env 后自行执行。本轮没有调用真实模型。旧 RELIABLE_PLANNER_MODEL / RELIABLE_SQL_MODEL 环境变量保留兼容；分发名 data-agent、内部包 data_agent 暂不重命名。

scripts/demo.py 是同一应用的薄启动器；scripts/evaluate.py 是显式付费评测入口。上次的脚本和 Python 模块路径已重命名，外部调用应按新路径更新。依赖版本未升级，只刷新本地入口元数据。

## Upstream & Attribution

基于 [eosho/langchain_data_agent](https://github.com/eosho/langchain_data_agent)，来源 fork 为 [777num/langchain_data_agent](https://github.com/777num/langchain_data_agent)。[MIT LICENSE](LICENSE) 与 **Copyright (c) 2025 Ernest Oshokoya** 保留。

上游提供 SQL 生成、验证、重试、执行、回答及配置/连接器。我们新增业务 Tool Calling、工具可靠性、预算、最小业务来源检查、模型适配与评测。本次整理也覆盖上游子图，但不将其标为个人原创。legacy/ 保留原学习链路，docs/upstream 和 docs/history 明确作为历史材料。

## 验证和边界

SQL 有业务表来源不代表符合用户意图。暂时性只读错误才重试；主图/子图预算和错误协议不因改名而放宽。普通 SQL 不再初始化可选绘图执行器，只有进入可视化节点才加载；可选外部服务未做真实验收。

历史六题原评分 4/6，同响应修正评分器后 5/6；C1 新六题任务与路径各 5/6；C2 仅 F 业务拒绝通过、路径未过。目录整理不构成新模型实验。生产部署、并发隔离、模型稳定性仍未完成。完整日志、密钥、虚拟环境和本机校验记录不提交；精选历史证据保存在 docs/evidence。

本次本地验收：**87 passed**；主线 Ruff/格式通过，完整说明见 [分层整理记录](docs/layout.md)。CI 的全仓遗留 lint 审计明确非阻塞，不能把它当作全仓 lint 通过。
