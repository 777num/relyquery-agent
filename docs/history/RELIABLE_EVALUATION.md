> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

> 源码已重新整理：当前入口为 main.py，SQL 实现在 nl2sql.py。本文的阶段记录和旧位置属于历史信息，当前阅读路径见 [READ_CODE.md](READ_CODE.md)。

# RelyQuery Agent：测试与评测交付记录

> 独立迁移说明：本文记录原工作区的历史实验/交付状态；原 .env 和完整 logs 不随本项目复制。当前迁移环境及检查结果见 [迁移报告](MIGRATION_REPORT.md)，精选历史结论见 evidence/reliable_p1_delivery.json。

## 证据边界

Mock 模型输出是预设；工具、原 SQL 节点和 SQLite 仍真实执行，用来验证工程契约。历史 DeepSeek 记录证明当时模型可以调用工具，不证明未来稳定性。同响应重评分不是新模型实验，不能重复计算请求与 Token。任务正确性、已知事实模式检查、工具路径效率分开记录。

精选字段及原文件 SHA-256 在 [evidence/reliable_p1_delivery.json](../evidence/reliable_p1_delivery.json)。完整来源留在 Git 忽略的 logs，公开克隆可能没有原文件。精选清单不包含密钥、账号配置、完整事件流或逐订单明细，也不是原始报告的替代品。

## 历史实验

| 阶段 | 范围与结果 | 来源文件（logs 内） |
| --- | --- | --- |
| 原三题真实实验 | 旧评分 2/3；B 金额正确但多查指标，C 有错误 LIMIT 解释 | deepseek_basic_20261112_1619.json |
| 原六题真实实验 | 原始旧评分 4/6，保留不改 | deepseek_full_20261112_1620.json |
| 评分器修正 | 同响应重评 5/6，不是新调用；F 编号等非业务数字导致原先误判，B 额外路径仍未通过旧评分 | deepseek_full_20261112_reviewed.json |
| C1 新指标重评 Baseline | 原六题响应任务检查 6/6、路径 4/6；只是评价维度拆分，不能替代上述历史评分或称为模型提升 | deepseek_c1_baseline_reassessed.json、deepseek_c1_comparison_20261112.json |
| C1 新一轮真实六题 | 任务/已知事实检查 5/6，路径 5/6；B/C 改善，F 暴露业务成功契约错误 | deepseek_c1_20261112_001.json |
| C2 唯一一次新 F | 正确返回 NO_BUSINESS_DATA_SOURCE，任务检查通过，路径未通过；其他五题未复测 | deepseek_c2_F_20261111_170556_477608.json |

旧评分未分离任务与路径，不能把旧 passed 直接解释成业务数值准确率。样本很少，没有稳定性统计；不报告泛化成功率，也不拼接成“C2 六题 6/6”。

| 任务 | C1 工具路径 | C1 实际业务结果 | C1 任务 / 路径 | C2 |
| --- | --- | --- | --- | --- |
| A 指标定义 | get_metric_definition | delivered 状态的 total_amount 合计 | 通过 / 通过 | 未复测 |
| B 全部金额 | query_sales_data | 47915.95，SQL 浮点返回按分位比较 | 通过 / 通过 | 未复测 |
| C 已交付口径与金额 | 定义 → 查询 | 31377.76，本次 LIMIT 解释正确 | 通过 / 通过 | 未复测 |
| D 订单数量 | query_sales_data | 208 | 通过 / 通过 | 未复测 |
| E 未知指标 | get_metric_definition | UNKNOWN_METRIC，说明未定义 | 通过 / 通过 | 未复测 |
| F 产品库存 | query_sales_data | 常量 SELECT 被错误包装为 ok=true；虽最终拒绝，契约仍失败 | 未通过 / 未通过 | business_failure；任务通过 / 路径未通过 |

C1 模型请求 21 次，输入/输出 Token 15893/2113，各题耗时相加 24.717 秒。C2 单 F 为 4 次、3025/895 Token、7.172 秒。不能比较成同范围性能提升；账单金额尚未确认。C2 文件名使用 UTC，与北京时间相差 8 小时。

## 判分与局限

`reliable/evaluation.py` 从原 JSON 独立计算金额和订单数，不向 Prompt 或工具注入参考值。检查工具 ID 对齐、数据库结果、最终数字与所需口径。拒绝任务要求解释不可用、不产生成功业务查询和伪业务数字。

拒绝检查仅排除列表编号及 SQL 参数，不能忽略任意数字。已有回归覆盖 LIMIT、反引号与 JSON 中业务数值。状态和 LIMIT 风险使用已知模式检查，仍需人工语义复核。原响应、原评分、修正结果分开保存。

F 新错误属于预期业务拒绝：实验 status 仍为 error，不能称为数据库执行异常，也不改成 completed。评测器只在 unsupported 类型中接受该受控终止，且保留 no_query_success 和路径检查。

## 离线测试与格式检查

P1-C.2 结束时 79 passed。本轮新增 3 项 CLI 回归，检查成功、失败及其退出码、quiet 显示；本轮最终实测结果见下方交付检查记录。

```powershell
$env:LANGSMITH_TRACING='false'
$env:LANGCHAIN_TRACING_V2='false'
$env:LANGCHAIN_TRACING='false'
.\.venv\Scripts\python.exe -X utf8 -B -m pytest -q -p no:cov -p no:cacheprovider -o addopts= --basetemp .migration-checks/pytest-temp tests --tb=short
.\.venv\Scripts\ruff.exe check --no-fix src/data_agent/reliable scripts/reliable_data_demo.py tests/test_delivery_demo.py
.\.venv\Scripts\ruff.exe format --check src/data_agent/reliable scripts/reliable_data_demo.py tests/test_delivery_demo.py
```

覆盖真实 SQL、结构化模型接口、工具参数与 ID、SQLite 真实锁异常、确定性 SQL 错误、预算、AST 来源及评测器误判。测试数量不是覆盖率。上面的 -o addopts= 关闭项目默认全仓库覆盖率门槛，不宣称达到默认门槛；本轮也不批量格式化上游代码。

## 付费入口（本轮未执行）

```powershell
# 使用新文件名，避免覆盖历史；每条命令都会产生真实 API 请求
.\.venv\Scripts\python.exe -X utf8 -B scripts\evaluate_reliable_agent.py --real --provider deepseek --basic --output logs/new_basic_run.json
.\.venv\Scripts\python.exe -X utf8 -B scripts\evaluate_reliable_agent.py --real --provider deepseek --output logs/new_full_run.json
```

--basic 为 A/B/C，默认六题，不属于普通 pytest。未来报告 C2 后完整结果必须另做一轮明确标记的新实验。原始日志不自动公开或提交；先分享精选清单，原始片段逐份审核。模式扫描只是辅助检查，不是完整防泄漏保证。

## 本轮交付检查结果

- 全部回归：**82 passed in 16.25s**；原有 79 项保留，新增 3 项 CLI 测试。本机记录为 logs/p1d_offline_tests.txt。
- Ruff check 与 format --check 均通过，范围为 Reliable 模块、演示脚本和新增 CLI 测试；没有批量修改其他文件。
- 两条 Mock 演示实际执行成功查询与业务拒绝；P1-D 真实模型请求为 **0**。
- .env 存在、被 Git 忽略且未被跟踪；完整 logs 被忽略。安全检查未读取 .env 内容，只检查存在/忽略状态。对可见文本与本地报告进行凭证模式扫描，未发现新增真实密钥暴露。
- 两个上游示例命中单独核验并保留：credentials.sample.json 仅有空 PEM 包装，无私钥主体；tests/test_a2a.py 是 localhost 测试用字面量 token，包含测试标记，不要用于真实服务。匹配值未输出。记录为 logs/p1d_security_check.json，不能据此宣称全面无泄漏。
- 已核验原始/修正评分报告的 messages 与 final_response 相同，精选来源 SHA-256 一致。LICENSE、依赖、原可靠性模块和历史报告保持不变；已有 .env.example、uv.lock 的未提交修改没有被覆盖。没有 Git 提交或自动公开日志。
- 交付文档的本地 Markdown 链接已检查，无缺失目标。录制成片、本人 Debug 讲解以及干净机器验收仍需后续完成。
