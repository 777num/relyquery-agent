# 演示与调试

```powershell
.\.venv\Scripts\python.exe -X utf8 -B main.py --mock --scenario success
.\.venv\Scripts\python.exe -X utf8 -B main.py --mock --scenario failure
```

成功退出 0，展示工具参数、对应调用 ID、SQL、SQLite 结果和口径；失败退出 1，展示 NO_BUSINESS_DATA_SOURCE。--quiet 只显示用户友好回答。Mock 不理解自由问题，也不证明真实模型自主选择。

VS Code 的 Debug RelyQuery Success (Mock) 指向根目录 main.py；原观察配置已改为 tests/legacy/test_intent_flow.py。先在 app.run_demo、MainNodes.call_model、SalesTools.query_sales_data、SQLNodes.execute_query、tool_policy.adapt_query_result 设断点，用 F5 跨节点观察。

真实模型仍为 --real --provider deepseek；自行配置 .env，注意实际费用，本轮不执行。独立评测脚本已重命名为 scripts/evaluate.py。

录屏展示当前 README 主线、Mock 成功、受控失败及测试结果；历史模型报告必须标注阶段，不得当作本轮实测。
