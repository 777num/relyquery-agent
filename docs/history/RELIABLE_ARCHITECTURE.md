> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

# RelyQuery Agent 当前架构

```mermaid
flowchart TD
    A[main.py] --> B[app.main / run_demo]
    B --> DB[local_data.sales_database]
    B --> C[ReliableDataAgent.run]
    C --> M[_call_model]
    M --> T[_call_tools / _execute_tool]
    T --> D[SalesTools.get_metric_definition]
    T --> Q[SalesTools.query_sales_data]
    Q --> SQL[nl2sql.py: 生成 → 校验 → 执行 → 子图回答]
    SQL --> R[ToolResult / 来源验证]
    D --> MSG[ToolMessage]
    R --> MSG
    MSG --> M
    MSG -->|终止错误| E[明确失败结束]
    M -->|无工具调用| F[最终回答]
```

阅读顺序和准确位置见 [READ_CODE.md](READ_CODE.md)。所有模块都是“导入和常量 → 公开入口/主要类 → 实现辅助函数”；导入模块时不会开始业务请求，只有 main.py 的启动调用才执行。

外层 ReliableState 管理消息、工具预算和错误账本；内层 AgentState 管理 SQL、校验与 QueryResult；工具适配层连接两者。contracts.py 集中外层状态和结果定义。ToolMessage 由 StructuredTool 执行后自动封装，兜底失败由 _tool_error 构造。

四层预算保持：工具 4 次、外层图 12 步、内层图 16 步、真实模型共享 12 次请求。模型预算通过 live.run_experiment 的回调生效；另有单请求超时、180 秒停止新请求及安全只读重试一次。来源检查仍不是完整语义一致性校验。

nl2sql.py 中图和节点来自 eosho/langchain_data_agent，保留 MIT 归属。graph.py 和两个旧 node 文件只是兼容导入；旧 DataAgentFlow 学习测试继续可用。连接器、配置、执行器等属于保留的上游支撑层，不需要先读完才能理解主链。
