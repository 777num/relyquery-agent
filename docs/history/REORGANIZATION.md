> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

# 源码整理记录

本次为阅读结构重排，没有新增 Agent 功能、调用真实模型或改动旧项目。

## 当前主线

main.py → reliable/app.py → reliable/agent.py → reliable/tools.py → nl2sql.py。

- app.main 位于启动模块前部，先显示参数/模型分支，再执行请求；参数解析和日志配置位于后部。
- ReliableDataAgent 按 __init__ → run → model → tools → dispatch → route 排列，错误显示与日志辅助函数位于类后。
- SalesTools 把依赖保存在实例上；两个工具都是可直接定位的类方法，工厂中不再嵌套函数定义。
- contracts.py 集中外层 State、工具参数、结果信封和错误码；presentation.py 集中输出。
- nl2sql.py 集中上游 SQL 图和节点，图组装、生成、验证、执行、重试、回答按层次排列；旧路径仅兼容导入。

## 精简

移除旧 CLI、UI、A2A 服务实现和对应控制台入口；移除 6 个云端灌数脚本、旧图生成脚本、5 份无关数据与 Chainlit 欢迎页。A2A 客户端例子移至 examples/upstream，4 份上游操作文档移至 docs/upstream。保留实际订单数据、全部有效回归及 DataAgentFlow 学习链路。

上游连接器、配置和执行器仍被 SQL 引擎/学习链路依赖，保留在原包中。没有为了缩小目录直接删除依赖中的实现。依赖清单未裁剪，分发名 data-agent 和内部包 data_agent 保留；仅更新控制台入口元数据，使用锁文件离线重装本地项目包，未新增依赖。

## 验证

- 原 82 项测试保持；兼容入口与新根入口共用相同断言，增加 3 个 CLI 用例。最终 **85 passed in 21.83s**。
- 原 DataAgentFlow 观察测试、SQLite 真实锁重试、SQL 来源、参数、协议与预算回归均通过。
- 根入口成功 Demo 返回实际查询值 31377.76，退出 0；失败 Demo 为 NO_BUSINESS_DATA_SOURCE，退出 1。
- 主线代码 Ruff 与 17 个文件格式检查通过；全仓仍有 163 项继承模块/测试 lint 遗留（exit 1），没有用全局忽略掩盖。
- 已比较外层 SYSTEM_PROMPT 和 SQL system_prompt 的解析值，均与整理前一致。历史模型响应和评分未改。
- 第一次测试的 3 个 setup error 来自运行权限与临时目录不一致，在同权限的新临时目录重跑后通过，没有删测试或改断言。

## 版本与备份

整理前已在本机临时目录保存完整暂存文件 ZIP 备份；检查结果同样位于临时目录，不放入公开证据中。本轮未提交，也未重置或更新用户原暂存区。新结构目前位于工作树，提交前需要检查 git status 并重新暂存新增/删除/移动文件；直接 git commit 会提交旧暂存快照。

旧文档里的源代码行号属于历史版本。当前准确位置以 READ_CODE.md 和源码为准。
