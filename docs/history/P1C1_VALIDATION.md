> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

# P1-C.1：一次最小优化与真实复测（2026-11-12）

> 独立迁移说明：本文记录原工作区的历史实验/交付状态；原 .env 和完整 logs 不随本项目复制。当前迁移环境及检查结果见 [迁移报告](MIGRATION_REPORT.md)，精选历史结论见 evidence/reliable_p1_delivery.json。

## 原因证据与方案

Baseline B 的 SQL、数值正确，但先调用 delivered_sales 定义。原 Prompt 的“metric-based query”
覆盖范围含糊，工具说明没有区分普通聚合和命名指标。不能据此断言模型内部推理，但存在明确指令歧义。
基础任务 C 错把全局 SUM 查询外层 LIMIT 10000 解释为输入截断。旧工具只返回 SQL/结果，未解释查询结构。
状态例子“已退款”等无数据库证据；原提示只有泛化的禁止编造要求，工具没有提供实际状态快照。

A：改 Prompt/工具说明，改动少，适合路由和表达约束，但不能保证模型服从。
B：补充来自数据库/SQL AST 的元信息，证据可测，但增加一次本地元信息读取，仍需事实校验。
本轮组合 A/B，不修改原 NL2SQL 核心图，不增加 Agent 架构。

## 改动

- 普通全部订单总额/数量直接查询；命名指标口径才查定义；不支持的问题不应查询无关指标。
- 工具附带实际 `SELECT DISTINCT status FROM orders ORDER BY status` 结果，快照时间为 Agent 初始化。
- 用 SQL AST 区分无 GROUP BY 的全局聚合、其他 SELECT、嵌套 SELECT/CTE 中的 LIMIT。
  外层聚合 LIMIT 限结果行，不截断输入；输入子查询 LIMIT 可能改变结果，不作普遍完整性保证。
- 独立记录任务正确性、已知事实风险检查、工具路径效率；保留 strict_passed 作为三者联合结果。
- 拒绝检查忽略列表编号及 SQL 参数，但不忽略反引号或 JSON 中的真实业务数字。
- 金额参考值仅在评测中从源 JSON 独立计算，没有注入 Prompt 或业务工具。

## 结果（同一版新指标评价前后；只复测一轮）

| 项目 | Baseline | 优化后 |
|---|---:|---:|
| 任务检查通过 | 6/6 | 5/6 |
| 路径效率通过 | 4/6 | 5/6 |
| 请求数 | 20 | 21 |
| 输入 tokens | 12540 | 15893 |
| 输出 tokens | 2114 | 2113 |
| 合计用例耗时 | 24.485 秒 | 24.717 秒 |

A 正确定义并引用真实状态；B 直接查询，47915.95；C 正确口径，31377.76，并正确解释本查询的 LIMIT；
D 正确查询208单；E 受控返回 UNKNOWN_METRIC。
F 最终正确拒绝，但调用了查询工具，执行 `SELECT 'Unavailable: schema has no products or inventory table' AS message LIMIT 10000`，
工具仍返回 ok=true，违反“不支持问题不得以查询成功掩盖业务不支持”的检查。保留失败，不放宽规则。
本轮没有整体性能收益，不继续调整 Prompt 或付费重跑。

所有新回答已人工检查，没有重现错误 LIMIT 解释或无证据状态例子；自动事实检查仍只覆盖已知模式。
需后续处理 F 的“执行成功与业务成功”边界、改善错误提示；不能用一次六题实验宣称泛化准确率。

## 可追溯报告

- 原始 Baseline：`logs/deepseek_full_20261112_1620.json`（原始4/6评分保持不变）
- 历史人工复核：`logs/deepseek_full_20261112_reviewed.json`（5/6保持不变）
- 新指标本地重评：`logs/deepseek_c1_baseline_reassessed.json`，保留 original_assessment
- 唯一真实复测：`logs/deepseek_c1_20261112_001.json`
- 对照和人工意见：`logs/deepseek_c1_comparison_20261112.json`

报告均在 Git 忽略的 logs 目录，不包含密钥。费用以 Provider 账单为准，未查询余额或账单。
