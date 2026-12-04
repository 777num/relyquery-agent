# 全项目分层整理记录

## 这次实际整理

- 当前入口为 main.py → data_agent/app.py。
- 主图在 main_graph/，子图在 sql_graph/；各自拥有 graph、nodes、state，函数按角色归位。
- 主图业务工具在 tools.py，错误/重试/结果适配在 tool_policy.py；跨模块函数使用明确公共名称。
- 原 SQL 图与节点正式迁移为 SQLAgentGraph / SQLNodes，原 ResponseNode 的回答方法并入 SQLNodes，共享同一模型和配置。
- 普通 SQL 不再实例化可视化代码执行器；保留可选节点，真正执行时才加载 legacy 执行器。
- 共用配置类型在 shared/configuration.py；Schema/示例格式化在 sql_graph/schema.py，不再依赖 YAML 加载器来阅读 SQL 主链。
- 模型、数据工厂、路径及显示在 runtime/；样例文件为 data/sample_sales.json，集中路径定义在 runtime/paths.py。
- 评测、测试与文档同步分层。旧兼容壳退役，旧 Python 模块及脚本路径需要更新；scripts/demo.py / scripts/evaluate.py 为新脚本名。
- 旧意图路由、远端适配、可选可视化放在 legacy/，保留原观察测试；历史记录和上游说明分别位于 docs/history 和 docs/upstream。

## 结果

最终完整回归：**87 passed in 20.27s**。原85项保留，新增两项 SQL 子图生命周期回归；没有通过删除断言提高通过数。

成功 Mock Demo 退出0，SQLite 实际值31377.76；失败退出1，NO_BUSINESS_DATA_SOURCE。安装后的 data-agent --help 退出0。所有验证使用 Mock 模型，无真实模型请求。

主线范围 Ruff 与34个文件格式检查通过。全仓只读 Ruff 尚有156项遗留，不能称为全部质量门禁通过。270个依赖兼容检查通过，未升级依赖；仅离线刷新本地项目的入口元数据。

已比较外层 SYSTEM_PROMPT、SQL/回答提示词的解析值及原始样例数据字节，均保持一致。旧 langchain_data_agent 的106个候选文件指纹未改变。模型评测原始结论未改，也没有新模型成功率。

CI 已调整为 Windows/Python3.12 的冻结依赖安装、主线 Ruff/格式、全量离线测试；全仓遗留 lint 是明确命名的非阻塞审计。配置已解析检查，本轮未在 GitHub 执行，不能称为 CI 实跑通过。

## Git 与安全

整理前的工作树已备份到本机临时 ZIP。本轮未 commit、push、reset 或更新原暂存区。新增和移动文件当前属于工作树变更，提交前必须审阅并重新暂存；直接提交会使用旧暂存快照。

.env、完整 logs、虚拟环境和本机检查记录不进入项目成果；本轮已做已知凭证模式扫描，无命中，不作为全面 DLP 保证。旧 MIT 版权和上游归属不变。
