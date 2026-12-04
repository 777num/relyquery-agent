# 快速阅读和 Debug 地图

主线：main.py → app.main/run_demo → MainAgentGraph.run → MainNodes.call_model/call_tools → SalesTools → SQLAgentGraph → SQLNodes → adapt_query_result → 回主图或结束。

graph.py 看组装和路由，nodes.py 看节点动作，state.py 看传递的数据。主图和子图采用同一组织方式。

| 文件 | 当前定义/行号 |
| --- | --- |
| [app.py](../src/data_agent/app.py) | main:27, run_demo:48, _parse_arguments:81, _configure_output:104 |
| [main_graph/graph.py](../src/data_agent/main_graph/graph.py) | MainAgentGraph:37, MainAgentGraph.__init__:40, MainAgentGraph.run:75, MainAgentGraph._route_after_model:118, MainAgentGraph._route_after_tools:122 |
| [main_graph/nodes.py](../src/data_agent/main_graph/nodes.py) | MainNodes:32, MainNodes.__init__:35, MainNodes.call_model:45, MainNodes.call_tools:66, MainNodes.execute_tool:107, make_tool_error_message:142, failure_response:155, log_tool_result:164 |
| [main_graph/state.py](../src/data_agent/main_graph/state.py) | MainState:9 |
| [main_graph/tools.py](../src/data_agent/main_graph/tools.py) | create_sales_tools:53, SalesTools:60, SalesTools.__init__:63, SalesTools.get_metric_definition:81, SalesTools.query_sales_data:87, SalesTools.as_tools:138, get_metric_definition:154, _business_context:174 |
| [main_graph/tool_policy.py](../src/data_agent/main_graph/tool_policy.py) | classify_sql_error:33, is_safe_read_query:69, retry_read_query_once:99, adapt_query_result:130, _query_rows:158 |
| [main_graph/contracts.py](../src/data_agent/main_graph/contracts.py) | ToolErrorCode:11, ToolResult:38, ToolResult._consistent_result:48, ToolResult.outcome:57, MetricInput:75, SalesQueryInput:82 |
| [sql_graph/graph.py](../src/data_agent/sql_graph/graph.py) | create_sql_graph:27, SQLAgentGraph:53, SQLAgentGraph.__init__:66, SQLAgentGraph.build:88, SQLAgentGraph.compile:126, SQLAgentGraph._should_retry:144, SQLAgentGraph._route_after_execute:163, SQLAgentGraph._visualize:178 |
| [sql_graph/nodes.py](../src/data_agent/sql_graph/nodes.py) | SQLNodes:38, SQLNodes.__init__:57, SQLNodes.generate_sql:93, SQLNodes.validate_sql:140, SQLNodes._validate_sql_query:156, SQLNodes.execute_query:220, SQLNodes.retry_sql:279, SQLNodes.generate_response:325, SQLNodes._get_schema_context:372, SQLNodes._build_prompt:399, SQLNodes._check_is_cosmos:426 |
| [sql_graph/state.py](../src/data_agent/sql_graph/state.py) | InputState:11, OutputState:23, SQLState:51 |
| [sql_graph/schema.py](../src/data_agent/sql_graph/schema.py) | SchemaFormatter:11, SchemaFormatter.format_schema_context:15, SchemaFormatter.format_few_shot_examples:55 |
| [sql_graph/validation.py](../src/data_agent/sql_graph/validation.py) | ValidationStatus:16, ValidationResult:25, SQLValidator:43, SQLValidator.__init__:140, SQLValidator.validate:159, SQLValidator._is_select_statement:216, SQLValidator._find_dangerous_functions:237, SQLValidator._enforce_limit:253, SQLValidator._validate_basic:280 |
| [sql_graph/inspection.py](../src/data_agent/sql_graph/inspection.py) | business_sources:14, _scope_business_sources:31, query_semantics:57 |
| [runtime/database.py](../src/data_agent/runtime/database.py) | sales_database:26 |
| [runtime/models.py](../src/data_agent/runtime/models.py) | run_experiment:30, DeepSeekChatOpenAI:99, DeepSeekChatOpenAI._get_request_payload:102, DeepSeekChatOpenAI.bind_tools:115, DeepSeekChatOpenAI.with_structured_output:120, ModelConfigurationError:133, LiveSettings:138, LiveSettings.from_env:151, LiveSettings.create_models:190, CallBudgetExceededError:231, redact:235, ExperimentUsage:253, ExperimentUsage.__init__:258, ExperimentUsage.on_chat_model_start:269, ExperimentUsage.on_llm_end:278, ExperimentUsage.on_tool_end:294, ExperimentUsage.on_chain_end:304 |
| [runtime/paths.py](../src/data_agent/runtime/paths.py) |  |

优先断点：app.run_demo、MainNodes.call_model、MainNodes.execute_tool、SalesTools.query_sales_data、SQLNodes.execute_query、tool_policy.adapt_query_result。

主图节点返回状态增量；StructuredTool 把返回 JSON 封装为对应 tool_call_id 的 ToolMessage。tool_policy 中的 adapt_query_result 可以返回业务失败，名称不预设成功。

四层预算仍是工具4次、主图12步、子图16步、真实模型共享12次；最后一层通过 runtime/models.py 的 ExperimentUsage 回调启用。数据库安全重试一次与原 SQL 生成重试是另外的机制。

测试：tests/main_graph 负责协议和工具可靠性；tests/sql_graph 负责 SQL 安全、来源与生命周期；tests/runtime 负责模型接口/预算；tests/integration 负责命令行；tests/legacy 保留原意图路由观察。

旧 data_agent.reliable、data_agent.graph、data_agent.nl2sql 和旧测试/脚本路径已经正式迁移。历史材料只作记录，不再作为当前断点指南。
