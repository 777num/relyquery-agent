> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

# RelyQuery Agent：真实模型验证

## 当前验证状态与 DeepSeek 配置

历史 DeepSeek 实测已完成：C1 六题任务检查与路径效率各 5/6；C2 仅 F 单项验证正确业务拒绝、路径仍未通过，未重新跑全部六题。详见 [交付评测记录](RELIABLE_EVALUATION.md)。本轮 P1-D 不发起真实请求，也不检查或展示密钥值。

项目根目录 `.env` 由用户本机维护；已有文件不覆盖，`.env.example` 只提供空白密钥与示例配置。
`python-dotenv` 已在项目依赖中，无需安装新包。

默认模型 `deepseek-flash`，基础 URL `https://api.deepseek.com`。
使用 Chat Completions 与 `extra_body={"thinking":{"type":"disabled"}}`。
外层使用原生 `bind_tools()`；内层覆盖默认结构化方法为 `function_calling`，用 Pydantic 校验结果，
不发送未获官方标准端点支持的 `response_format=json_schema`，不启用 Beta strict。
移除 LangChain 内层附带的、DeepSeek Chat Completions 未文档化的 `parallel_tool_calls` 参数。
将已安装 ChatOpenAI 自动生成的 `max_completion_tokens` 转回 DeepSeek 文档中的 `max_tokens`。
预算、超时、自动重试次数和脱敏机制沿用原实现。

官方依据：
- https://api-docs.deepseek.com/api/create-chat-completion/
- https://api-docs.deepseek.com/guides/tool_calls/
- https://api-docs.deepseek.com/guides/thinking_mode/

以下命令仅在用户填好 Key 并确认后执行，本轮不发起真实请求：

```powershell
# 最小单工具任务
.\.venv\Scripts\python.exe -X utf8 scripts\reliable_data_demo.py --real --provider deepseek --question "什么是已交付销售额？"
# 三条基础业务任务
.\.venv\Scripts\python.exe -X utf8 scripts\evaluate_reliable_agent.py --real --provider deepseek --basic --output logs/deepseek_basic.json
# 六条完整评测
.\.venv\Scripts\python.exe -X utf8 scripts\evaluate_reliable_agent.py --real --provider deepseek --output logs/deepseek_full.json
```

加 `--quiet` 可关闭演示详细输出。`--scenario success/failure` 提供两个问题，在真实模式不固定工具路径。切换 Provider 时，请同时清除或调整 `.env` 中的
`RELIABLE_PLANNER_MODEL` 和 `RELIABLE_SQL_MODEL`，避免把 DeepSeek 模型名传给其他 Provider。
HTTP 内存模拟测试不等于 DeepSeek 服务端真实验收，也不记为真实模型成功记录。

OpenAI/Azure 适配仍保留，离线接口测试不等于相应服务端验收；当前真实模型证据为 DeepSeek。不能从 Mock 测试推导真实成功率。

## 配置

使用项目已安装的 `langchain-openai`，不修改原 Provider 工厂或远端数据库配置。
项目 `.env` 已被 Git 忽略，也可在当前进程设置环境变量。密钥只在本机填写，不发到聊天或提交。

OpenAI：`OPENAI_API_KEY`，可选 `OPENAI_MODEL=gpt-4.1-mini`。
Azure：`AZURE_OPENAI_API_KEY`、`AZURE_OPENAI_ENDPOINT`、`AZURE_OPENAI_DEPLOYMENT`，
可选 `AZURE_OPENAI_API_VERSION=2024-12-01-preview`。部署必须指向支持工具调用和结构化输出的模型。
GPT-4.1 mini 官方能力：https://developers.openai.com/api/docs/models/gpt-4.1-mini
文档能力不能证明你的 Azure 部署、账号权限或网络可用，需实际实验确认。

可用 `RELIABLE_PLANNER_MODEL`、`RELIABLE_SQL_MODEL` 分别覆盖外层模型和内部模型（Azure 中是部署名称）。
超时 30 秒、每次输出最多 1200 tokens、SDK 自动重试 0 次。
每题外层和内部模型共享最多 12 次调用额度，180 秒后不再发起新请求；在途请求受请求超时限制，非 SQL 硬取消。
原有 4 次工具预算、12 步外层和16步内层限制继续生效。六题最多72次模型请求。

## 命令（PowerShell，项目根目录）

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\reliable_data_demo.py --mock
.\.venv\Scripts\python.exe -X utf8 scripts\reliable_data_demo.py --real --provider openai
.\.venv\Scripts\python.exe -X utf8 scripts\reliable_data_demo.py --real --provider azure_openai --quiet
.\.venv\Scripts\python.exe -X utf8 scripts\evaluate_reliable_agent.py --real --provider openai
```

`--question` 可指定问题，`--quiet` 只显示最终回答。评测 `--basic` 只执行 A/B/C，默认运行全部六题。
缺凭证时评测生成 `status=not_run` 的逐项报告并以退出码2结束，不自动切换 Mock。
报告在 `logs/reliable_real_eval.json`（Git 忽略），含工具参数、调用/返回 ID、SQL、结果、最终回答、逐项检查、token 和耗时。
实际费用必须核对 Provider 账单；执行后 `usd_cost=null` 表示尚未确认金额，不表示免费。没有发起请求时费用为0。

## 验证范围

A指标口径；B全部订单金额；C已交付金额及口径；D订单数；E未知退款率指标；F缺失的产品库存数据。
金额/订单数参考值从源 JSON 独立计算，未注入模型提示词或业务工具。
严格检查调用顺序、ID、实际结果和回答数字。拒绝文本使用保守关键词检查，需人工复核措辞和语义；不会使用另一个付费模型判分。
默认 pytest 不调用付费接口。真实六题未通过前不新增 Web 页面。
