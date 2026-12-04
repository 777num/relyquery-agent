# 主图和 SQL 子图的职责

```mermaid
flowchart TD
 A[main.py / app.main] --> B[runtime: 模型与 SQLite]
 B --> C[MainAgentGraph.run]
 C --> D[MainNodes.call_model]
 D -->|tool_calls| E[MainNodes.call_tools]
 E --> F[SalesTools.get_metric_definition]
 E --> G[SalesTools.query_sales_data]
 G --> H[SQLAgentGraph]
 H --> I[SQLNodes: 生成 → 校验 → 执行 → 回答]
 I --> J[tool_policy: 业务来源与结果适配]
 F --> K[ToolMessage]
 J --> K
 K -->|继续| D
 K -->|终止错误| L[明确失败]
 D -->|无工具调用| M[最终回答]
```

main_graph/state.py 是外层 MainState；sql_graph/state.py 是内层 SQLState。工具适配把子图 QueryResult 转成 ToolResult JSON，再由 StructuredTool 封装为匹配 ID 的 ToolMessage。子图的回答文字不作为工具业务成功依据。

graph.py 放流程关系，nodes.py 放“这一站做什么”。主图工具在 tools.py，错误分类/重试/结果适配在 tool_policy.py。SQL 文本、Schema、Prompt、语法安全验证和纯 AST 来源分析分别位于 sql_graph 的 sql_text/schema/prompts/validation/inspection。

上游原 ResponseNode 的职责并入 SQLNodes，复用同一个模型和配置；节点名称和结构化输出协议保留。可视化分支保留，但执行器延迟到节点真正运行时创建，普通 SQL 不初始化它。

runtime/paths.py 是路径的唯一来源；数据库与模型配置不访问旧项目。shared/configuration.py 是双方共用的配置类型；legacy/ 只保留原意图链、远端适配和可选绘图。没有新增多 Agent、通用网关或新的业务工具。

预算仍为工具 4 次、主图 12 步、SQL 子图 16 步、真实模型共享 12 次请求。第四层由 runtime/models.py 的回调启用。180 秒停止新请求不是硬取消在途 SQL；确定性 SQL 错误不在工具层盲目重试。
