> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

# RelyQuery Agent 演示

在新项目根目录选择本机 .venv 解释器：

```powershell
.\.venv\Scripts\python.exe -X utf8 -B main.py --mock --scenario success
.\.venv\Scripts\python.exe -X utf8 -B main.py --mock --scenario failure
```

成功退出 0，展示工具、SQL、实际 SQLite 返回和最终口径。库存失败预期退出 1，详细显示 NO_BUSINESS_DATA_SOURCE 与状态传播；--quiet 只显示友好回答。Mock 不模拟数据库执行结果。

VS Code 选择 Debug RelyQuery Success (Mock)，入口已经指向根目录 main.py。函数断点按当前 READ_CODE.md 设置；旧文档行号仅是历史记录。

原 scripts/reliable_data_demo.py 命令仍可用，但它只转发到同一个 app.main。--real --provider deepseek 会产生真实费用，本次不运行。

录屏可依次展示：README 的主链、成功结果、业务失败、回归记录。必须标注 Mock 与历史真实模型证据，不能混称实时真实模型成功。
