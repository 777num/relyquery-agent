> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

> 源码已重新整理：当前入口为 main.py，SQL 实现在 nl2sql.py。本文的阶段记录和旧位置属于历史信息，当前阅读路径见 [READ_CODE.md](READ_CODE.md)。

# RelyQuery Agent：实习材料与个人学习清单

以下依据当前增量实现拟写。投递前应亲自 Debug、能解释每项贡献；上游 NL2SQL、多 Agent 路由与数据库连接器不能写成个人原创。

## 项目介绍

RelyQuery Agent 是基于开源 langchain_data_agent 的业务查询实践项目。复用原 NL2SQL 子图，新增 LangGraph 业务工具循环，把指标定义与真实 SQLite 查询接入同一消息流程，重点解决参数校验、工具失败传播、安全重试、执行预算和 SQL 业务来源验证。已完成离线回归及有限 DeepSeek 实测，支持成功查询和受控失败演示，尚未完成生产部署或完整意图语义验证。

## 简历初稿（三条）

- 基于开源 LangGraph NL2SQL 项目新增轻量业务 Agent，将原 SQL 子图包装为查询工具，与指标定义工具组成动态 Tool Calling 循环；支持 Planner、SQL 模型及 SQLite 独立注入，完成真实 DeepSeek 工具调用验证。
- 实现 Pydantic 参数校验及结构化 ToolResult，处理业务失败分类、批量调用 ID 对齐、调用/递归预算，以及已知 SQLite 暂时性只读错误的单次重试；利用 SQLGlot 作用域检查修复“SQL 执行成功但无业务表来源仍返回成功”的缺陷。
- 建立 Mock 模型结合真实 SQLite 的离线回归及独立真实模型评测入口，交付时 82 项离线测试通过；分离任务正确性与工具路径效率，保留 C1 六题、C2 单 F 证据，提供可复现 CLI 和故障演示，不宣称泛化准确率或线上收益。

## 重点难题：SQL 成功但业务失败

库存问题曾被转成 `SELECT 'Unavailable...' AS message`。SQLite 允许常量 SELECT，原图正常执行，旧适配层直接返回 ok=true，但没有查询业务数据。缺口在业务成功判断，不能只看数据库是否抛异常。

修复保持原图不变：在工具成功结果构建前，用 SQLGlot 沿实际引用的作用域检查可用 orders 物理表，排除字符串、系统表、未使用和纯常量同名 CTE。无来源返回 NO_BUSINESS_DATA_SOURCE / business_failure，保留调用 ID、写入状态并终止。显示层可友好表达，底层语义不变。

证据来自 C1 F 错误成功记录、C2 一次真实 F 拒绝，以及真实 SQLite 的聚合/子查询/无来源回归。边界：引用 orders 不证明口径正确，例如错误状态过滤仍可能通过。

## 五个面试追问与参考回答

**1. 和固定工作流有什么区别？Mock 能证明自主调用吗？**

外图只规定 model/tools 循环，不规定工具顺序。bind_tools 提供描述和参数 Schema，模型通过 AIMessage.tool_calls 选择调用，再接收相同 ID 的 ToolMessage。Mock 是预设，只验证工程契约；自主选择的证据来自历史 DeepSeek 响应，不能用 Mock 代替。

**2. 为什么复用原子图？两层 State 怎么连接？**

原图已有生成、校验、重试、执行和回答，包装能减少重复实现。ReliableState 管理消息和工具预算；工具给子图传独立 AgentState，再把 QueryResult 转 ToolResult。两份状态不混用，子图回答文本也不能替代数据库结果作为成功证据。

**3. AST 比搜索 FROM orders 好在哪里？是不是就语义正确了？**

字符串可能出现在常量或注释里，别名和 CTE 还会遮蔽表名。作用域分析能找到实际引用的物理来源，但不能证明用户意图与 SQL 一致。因此称为最小业务来源检查，不称为完整语义校验。

**4. 为什么不重试所有错误？怎么阻止循环？**

非法参数、不存在字段、权限或缺数据通常不会因同样重试恢复。只对已知 SQLite busy/locked 且符合保守只读白名单的 SQL 再执行一次，不再调用模型。工具最多 4 次，外/内图限 12/16 步，真实模型另有共享请求预算与超时；拒绝的调用也必须补 ToolMessage。

**5. 能说准确率 100% 吗？如何避免评测放水？**

不能。历史六题原始旧评分 4/6，同响应修正误判后 5/6；C1 新六题任务与路径各 5/6，C2 只复测 F。参考值独立来自 JSON，不注入模型；保留原评分，任务和路径分开；F 正确拒绝但多调用工具，仍标效率未通过。样本少，规则有限，需要人工复核及更广实验。

## 亲自 Debug 的位置

下表 reliable/ 指 src/data_agent/reliable/；graph.py 与 nodes/ 均位于 src/data_agent/。

| 顺序 | 文件与真实函数 | 观察什么 |
| --- | --- | --- |
| 1 | scripts/reliable_data_demo.py：run_demo | 仅预设模型输出，没有直接伪造 ToolResult；SQLite 仍执行 |
| 2 | reliable/agent.py：__init__、_call_model | bind_tools、AIMessage.tool_calls 的 name/args/id，messages 合并 |
| 3 | reliable/agent.py：_execute_tool、_call_tools | 参数、对应 ID、预算、tool_errors 与 State.error |
| 4 | reliable/tools.py：create_sales_tools 内 query_sales_data | question 如何进入独立子图；thread_id、recursion_limit 和返回结果 |
| 5 | graph.py：create_data_agent、_should_retry；nodes/data_nodes.py：generate_sql、validate_sql、execute_query | 上游边界、LIMIT 变换、真正 db.run 的位置 |
| 6 | reliable/tools.py：business_sources、_scope_business_sources、_successful_query | 业务来源检查如何将数据库成功转为业务失败 |
| 7 | reliable/tools.py：_retry_read_query | 在 test_tool_reliability.py 中复现真实 SQLite 锁，确认同一 SQL 最多两次执行 |
| 8 | reliable/live.py：DeepSeekChatOpenAI、run_experiment；reliable/evaluation.py：_evaluate | 用离线接口测试看结构化输出和脱敏，观察任务/效率拆分，无需 Key |

最短练习：调试 tests/test_business_query_sources.py 的库存失败测试，在 _successful_query 和 _call_tools 下断点。VS Code 现有 “Debug NL2SQL Observation” 仍指向原学习测试；本轮不改其配置。需要调新测试时，可复制现有 pytest 调试配置，把目标文件改为 tests/test_business_query_sources.py，再用 F5 启动。不要打开 .env 录屏。

## 展示前尚缺

视频文件需要本人录制；本人应完成上述 Debug 并能独立解释实现。干净机器安装、生产部署、并发隔离、真实模型稳定性与 C2 后完整六题均未完成，不能写成已完成的生产能力。本轮不因此继续增加功能或产生 API 成本。
