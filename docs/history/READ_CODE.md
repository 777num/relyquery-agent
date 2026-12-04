> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

# 按人阅读的顺序看代码

从根目录 main.py 开始。它只负责启动，真正主流程在 app.py 最前面的 main 函数。函数定义不会在被读到时自动执行业务，调用才会执行；本次已经消除工具工厂内部的函数定义。

| 文件 | 定义及当前位置 |
| --- | --- |
| `src/data_agent/reliable/app.py`（历史位置） | main:27, run_demo:48, _parse_arguments:81, _configure_output:104 |
| `src/data_agent/reliable/agent.py`（历史位置） | ReliableDataAgent:59, ReliableDataAgent.__init__:62, ReliableDataAgent.run:95, ReliableDataAgent._call_model:139, ReliableDataAgent._call_tools:160, ReliableDataAgent._execute_tool:201, ReliableDataAgent._route_after_model:236, ReliableDataAgent._route_after_tools:240, _tool_error:247, _failure_response:260, _log_tool_result:269 |
| `src/data_agent/reliable/tools.py`（历史位置） | create_sales_tools:63, SalesTools:70, SalesTools.__init__:73, SalesTools.get_metric_definition:91, SalesTools.query_sales_data:97, SalesTools.as_tools:148, get_metric_definition:167, _business_context:187, _sql_error_code:210, _safe_read_query:246, _retry_read_query:276, _successful_query:307, _query_rows:335, business_sources:348, _scope_business_sources:365, query_semantics:391 |
| `src/data_agent/nl2sql.py`（历史位置） | create_data_agent:43, DataAgentGraph:69, DataAgentGraph.__init__:82, DataAgentGraph.build:113, DataAgentGraph.compile:153, DataAgentGraph._should_retry:171, DataAgentGraph._route_after_execute:190, DataAgentNodes:206, DataAgentNodes.__init__:225, DataAgentNodes.generate_sql:260, DataAgentNodes.validate_sql:307, DataAgentNodes._validate_sql_query:323, DataAgentNodes.execute_query:387, DataAgentNodes.retry_sql:446, DataAgentNodes._get_schema_context:492, DataAgentNodes._build_prompt:519, DataAgentNodes._check_is_cosmos:546, ResponseNode:559, ResponseNode.__init__:575, ResponseNode.generate_response:586 |
| `src/data_agent/reliable/contracts.py`（历史位置） | ToolErrorCode:15, ToolResult:42, ToolResult._consistent_result:52, ToolResult.outcome:61, MetricInput:79, SalesQueryInput:86, ReliableState:95 |

推荐路径：main.py → app.main → app.run_demo → agent.__init__/run → _call_model → _call_tools → _execute_tool → SalesTools.query_sales_data → DataAgentGraph → DataAgentNodes → ToolResult → 外层回答。

不要把旧 graph.py / nodes/data_nodes.py / nodes/response.py 当作实现入口，它们是为旧测试和导入保留的薄兼容层。

支撑文件：local_data.py 是数据工厂，demo_models.py 是 Mock 输出脚本，live.py 是真实模型运行和预算，presentation.py 只负责显示，evaluation.py 只负责评测。

调试时按 F5 在这些节点间跳转，先观察输入和返回，再看工具后半部分的 SQL 校验/重试辅助函数。原测试不删除，失败场景也不改成成功。
