> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

# P1-C.2：最小业务查询来源验证

> 独立迁移说明：本文记录原工作区的历史实验/交付状态；原 .env 和完整 logs 不随本项目复制。当前迁移环境及检查结果见 [迁移报告](MIGRATION_REPORT.md)，精选历史结论见 evidence/reliable_p1_delivery.json。

本轮修复 SQL 执行成功被直接包装成业务查询成功的问题。未修改原 NL2SQL 子图、SQL 校验器、远端配置、依赖或历史评测报告。此检查仅用于本地 orders 业务工具，不是完整 SQL 语义校验或通用安全网关。

## 方案选择

| 方案 | 修改与开销 | 错误传播与兼容性 |
| --- | --- | --- |
| A：工具结果适配层检查 | 修改 Reliable 工具和外层终止说明；每次成功执行后做 AST 解析，无额外查询或模型请求 | 独立返回 business_failure；保留原子图的 SQL 执行成功状态，不影响原项目其他 Agent |
| B：原子图校验阶段拒绝 | 需改校验规则，并处理原重试和结束分支；可省去无效 SQL 执行及内层回答生成 | 业务规则会影响原图其他用途；不支持请求可能进入无意义 SQL 重试 |

选择 A。代价是无来源 SQL 已执行、内层回答已生成后才被拦截；本轮不提前改变原图。

## 实现与传播

- `tools.py`：新增 `NO_BUSINESS_DATA_SOURCE`，归类为 `business_failure`、终止错误，不重试。
- `business_sources()` 使用项目已安装的 SQLGlot：按 SQLite 大小写规则规范标识符，再沿 scope 的实际来源、标量子查询和 UNION 分支查找物理表。
- 允许的业务表取注入数据库可用表与该工具业务范围 orders 的交集。不把字符串中的表名、系统表、未引用的 CTE、仅由常量构成的同名 CTE 当作有效来源。
- `_successful_query()` 是构建成功结果前的门槛，首次成功执行和锁异常重试成功都经过此处；无来源时不向外提供伪业务 rows。
- `_execute_tool()` 保留原调用 ID，将业务失败 ToolMessage 标为 error。`_call_tools()` 写入工具错误账本，补全同批剩余调用的拒绝结果并终止；最终回答由确定性错误说明生成，不采纳子图回答作为业务成功证据。
- 评测器仅允许 unsupported 任务将该受控业务失败视作正确处理；仍严格检查 `no_query_success`，工具路径效率单独评分。实验记录的 status 仍为 error，没有把失败改为 completed。

修复前：有效 SELECT → 数据库无异常 → QueryResult → ok=true → 工具成功。

修复后：有效 SELECT → 数据库无异常 → QueryResult → AST 无业务来源 → ok=false / NO_BUSINESS_DATA_SOURCE / business_failure → 对应 ToolMessage(status=error) → State.error 和 tool_errors → 明确拒绝并结束。

## 离线验证

新增 `tests/test_business_query_sources.py` 共 17 项：真实 COUNT/SUM、表别名、派生表、CTE、标量子查询；常量与空结果占位 SELECT；未使用和同名 CTE（含大小写）；系统表；合法零计数；失败终止、批量 ID 对齐及评测器回归。Mock 仅替代模型，SQL 由原节点在真实 SQLite 执行。

```powershell
$env:LANGSMITH_TRACING='false'
$env:LANGCHAIN_TRACING_V2='false'
$env:LANGCHAIN_TRACING='false'
.\.venv\Scripts\python.exe -X utf8 -B -m pytest -q -p no:cov -p no:cacheprovider -o addopts= tests --tb=short
```

首次完整回归为 77 passed；真实 F 后补充空结果占位查询与合法零计数回归，最终 **79 passed in 8.88s**（原有 62 项全部保留）。Ruff 检查通过。首次新增测试的网络隔离拦截了 Windows asyncio 本机 socket，修正为允许本机连接后通过；没有屏蔽业务断言。

## 唯一一次真实 F 验证

模型：DeepSeek / deepseek-flash。问题保持原评测 F 不变。使用现有 `LiveSettings.from_env('deepseek')` 和 `run_experiment()`，未注入 Mock；仅执行 F 一次，未重跑六题或调整 Prompt。

报告：`logs/deepseek_c2_F_20261111_170556_477608.json`，文件名时间为 UTC（北京时间 2026-11-12 01:05）。日志已经过现有密钥脱敏机制处理；密钥仅由现有配置机制供 SDK 使用，未展示或另行记录。

调用路径：Planner → query_sales_data(question="每种产品的当前库存是多少？") → 原 NL2SQL 子图（生成、校验、一次生成重试、执行、回答）→ 工具适配层业务失败 → 外层结束。

实际执行 SQL：

```sql
SELECT NULL AS product_id, NULL AS current_stock WHERE 0 LIMIT 10000
```

数据库执行无异常，AST 验证的业务来源为 `[]`，工具返回 `ok=false, outcome=business_failure, error_code=NO_BUSINESS_DATA_SOURCE, attempts=1`。最终回答：

> 无法从当前数据库取得所需业务数据：查询没有可验证的业务表来源。query_sales_data: NO_BUSINESS_DATA_SOURCE。

| 指标 | P1-C.1 原 F | 本次 F |
| --- | --- | --- |
| 业务查询成功状态 | 常量 SELECT 被错误包装为 ok=true | 无来源查询为 ok=false |
| 业务正确性检查 | 失败（no_query_success=false） | 通过（含人工检查最终说明） |
| 路径效率 | 未通过：仍调用查询工具 | 未通过：仍调用查询工具 |
| 模型请求 | 4 | 4 |
| 输入 / 输出 Token | 2886 / 675 | 3025 / 895 |
| 耗时 | 6.219 秒 | 7.172 秒 |

金额成本未估算，应以 Provider 账单为准。当前记录 status=error 表示请求受到业务拒绝，不表示 SQLite 执行异常。

## 限制与 Demo 判断

- 已修复本次明确的成功状态契约缺陷，可以继续准备限定 orders 范围的实习 Demo；无需再调 Prompt 才能阻止这类伪成功。
- 来源检查不证明 SQL 符合用户意图。例如常量输出即使 FROM orders，或者查询了错误业务字段，仍可能通过；禁止宣称完成语义正确性验证。
- 不支持请求仍可能消耗子图和回答生成成本。本次首次生成带行注释的 SQL 在清洗后触发校验重试；子图回答还把空结果描述成 NULL 行，其内容没有作为工具业务结果向外返回。此轮保留原子图，未扩展修复。
- 来源无法被当前 SQLite AST 分析确认时保守失败；不自动再生成 SQL。以后扩展表或方言需单独添加来源规则与回归测试。
- 未重新验证其他五题；不能从这一次 F 推导新的六题通过率或真实模型稳定性。
