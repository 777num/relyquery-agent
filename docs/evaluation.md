# 回归与评测

当前测试按 main_graph、sql_graph、runtime、evaluation、integration、legacy 分类。文件只迁移并更新 import/项目根路径；原 85 项断言保留。新增 SQL 生命周期回归验证普通 SQL 不创建执行器，以及可选绘图边界按需初始化，不访问外部服务。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m pytest -q -p no:cov -p no:cacheprovider -o addopts= tests
.\.venv\Scripts\ruff.exe check --no-fix main.py src/data_agent/app.py src/data_agent/main_graph src/data_agent/sql_graph src/data_agent/runtime src/data_agent/evaluation src/data_agent/shared scripts/demo.py tests/integration/test_cli.py tests/sql_graph/test_lifecycle.py
```

上面的 -o addopts= 关闭项目默认全仓覆盖率门槛，不宣称覆盖率达标。继承的 legacy 层仍有 lint 遗留；主线检查与全仓检查不能混称。

历史真实模型记录见 history/，精选脱敏证据见 evidence/。原始评分、同响应修正、C1 完整六题、C2 单 F 分开保存。任务正确性与工具路径效率分开；没有本轮真实模型请求，也没有新的六题成功率。

.env、完整 logs、.venv、缓存和 .migration-checks 被忽略。历史材料中的旧路径和行号不适用当前代码，以 debugging.md 为准。

最终本地验收为 **87 passed in 20.27s**，成功/失败 Demo 退出码为0/1；主线 Ruff、格式、依赖检查通过。上游遗留层全仓 lint 尚有156项。发布后的 [GitHub CI](https://github.com/777num/relyquery-agent/actions/runs/47357847029) 已完成并通过，执行离线回归和主线 Ruff 检查。
