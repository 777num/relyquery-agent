"""Console presentation only; never changes tool outcomes."""

# ruff: noqa: RUF001, T201 -- Chinese CLI output.
import json


def display_record(record: dict, *, quiet: bool = False) -> None:
    """Render evidence without changing the agent's error code or execution result."""
    answer = record["final_response"]
    if record.get("error") == "NO_BUSINESS_DATA_SOURCE":
        answer = "未能从当前数据库取得所需业务数据，无法给出可靠结果。"
    if quiet:
        print(answer)
        return
    print(f"模式：{record.get('mode', '真实模型（付费 API）')}")
    print(f"用户：{record['question']}")
    for message in record["messages"]:
        if message["type"] == "ai_message":
            for call in message["tool_calls"]:
                print(f"LLM → {call['name']} (id={call['id']})")
                print(f"  参数：{json.dumps(call['args'], ensure_ascii=False)}")
        elif message["type"] == "tool_message":
            _display_tool_message(message)
    if record.get("error"):
        _display_failure(record)
    if "tool_call_count" in record:
        print(f"工具调用数：{record['tool_call_count']}")
    if "model_calls" in record:
        print(
            f"模型请求数：{record['model_calls']}；"
            f"Token 输入/输出：{record['input_tokens']}/{record['output_tokens']}；"
            f"耗时：{record['elapsed_seconds']} 秒"
        )
    print(f"最终回答：{answer}")


def _display_tool_message(message: dict) -> None:
    payload = json.loads(message["content"])
    print(f"ToolMessage (tool_call_id={message['tool_call_id']})")
    print(
        f"  ok={payload['ok']} outcome={payload['outcome']} "
        f"error_code={payload['error_code']} attempts={payload['attempts']}"
    )
    data = payload.get("data") or {}
    if message["name"] == "query_sales_data":
        print(f"  SQL：{data.get('sql', '未生成')}")
        print(f"  业务来源：{data.get('business_sources', '未确认')}")
        if payload["ok"]:
            print(f"  数据库结果：{data['rows']}")
    elif data.get("definition"):
        print(f"  指标口径：{data['definition']}")
    if not payload["ok"]:
        print(f"  工具错误：{payload['error']}")


def _display_failure(record: dict) -> None:
    if record["error"] == "NO_BUSINESS_DATA_SOURCE":
        print(
            f"错误传播：ToolResult → ToolMessage → State.error={record['error']} → 结束"
        )
    else:
        print(f"请求错误：{record['error']}；已观测的工具结果见上方记录。")
    print(f"底层最终说明：{record['final_response']}")
