"""Business-source regressions: fake only models, execute the original SQL graph."""

# ruff: noqa: RUF001, RUF003 -- Chinese questions and teaching comments.

import json
import socket

from langchain_core.messages import AIMessage, ToolMessage
import pytest
from sqlalchemy import event

from data_agent.evaluation.evaluator import evaluate, expected_values
from data_agent.main_graph import MainAgentGraph
from data_agent.main_graph.contracts import ToolErrorCode, ToolResult
from data_agent.main_graph.tools import create_sales_tools
from data_agent.runtime.database import sales_database
from data_agent.runtime.mock_models import OfflineDemoModel


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        monkeypatch.setenv(name, "false")

    connect = socket.socket.connect

    def deny_network(sock, address):
        # Windows asyncio 用本机 socket 创建事件循环；只禁止外部连接。
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)
        raise AssertionError("This test must not contact a service")

    monkeypatch.setattr(socket.socket, "connect", deny_network)


async def run_query(db, sql):
    tool = create_sales_tools(OfflineDemoModel(sql=sql), db)[1]
    return ToolResult.model_validate_json(
        await tool.ainvoke({"question": "查询订单统计值"})
    )


@pytest.mark.parametrize(
    ("sql", "oracle"),
    [
        ("SELECT COUNT(*) FROM orders", "count"),
        ("SELECT ROUND(SUM(total_amount), 2) FROM orders", "all_sales"),
        ('SELECT ROUND(SUM(o.total_amount), 2) FROM main."ORDERS" AS o', "all_sales"),
        (
            "SELECT ROUND(SUM(s.total_amount), 2) FROM (SELECT total_amount FROM orders) AS s",
            "all_sales",
        ),
        (
            "WITH sales AS (SELECT total_amount FROM orders) SELECT ROUND(SUM(total_amount), 2) FROM sales",
            "all_sales",
        ),
        (
            "SELECT (SELECT ROUND(SUM(total_amount), 2) FROM orders) AS sales",
            "all_sales",
        ),
    ],
)
async def test_real_aggregate_sources_are_accepted(sql, oracle):
    with sales_database() as db:
        result = await run_query(db, sql)
    assert result.ok and result.outcome == "success"
    assert result.data["business_sources"] == ["orders"]
    assert result.data["rows"] == [[float(expected_values()[oracle])]]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 AS total",
        "SELECT NULL AS product_id, NULL AS current_stock WHERE 0 LIMIT 10000",
        "SELECT 'orders' AS message",
        "WITH unused AS (SELECT * FROM orders) SELECT 'No data' AS message",
        "WITH orders AS (SELECT 1 AS total_amount) SELECT SUM(total_amount) FROM orders",
        'WITH orders AS (SELECT 1 AS total_amount) SELECT SUM(total_amount) FROM "ORDERS"',
        "SELECT COUNT(*) FROM sqlite_master",
    ],
)
async def test_executable_sql_without_business_source_is_a_business_failure(sql):
    statements = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    with sales_database() as db:
        event.listen(db._engine, "before_cursor_execute", capture)
        result = await run_query(db, sql)
    # SQL 确实执行过；失败来自业务来源检查，不是 Mock 返回或数据库异常。
    assert statements.count(result.data["sql"]) == 1
    assert not result.ok and result.outcome == "business_failure"
    assert result.error_code == ToolErrorCode.NO_BUSINESS_DATA_SOURCE
    assert result.attempts == 1
    assert result.data["business_sources"] == [] and "rows" not in result.data


async def test_zero_count_with_a_real_source_is_still_successful():
    with sales_database() as db:
        result = await run_query(db, "SELECT COUNT(*) FROM orders WHERE 0")
    assert result.ok and result.data["rows"] == [[0]]
    assert result.data["business_sources"] == ["orders"]


@pytest.mark.parametrize("batch", [False, True])
async def test_inventory_failure_terminates_with_matching_tool_result(caplog, batch):
    call = {
        "name": "query_sales_data",
        "args": {"question": "查询产品库存"},
        "id": "inventory-query",
        "type": "tool_call",
    }
    calls = [call]
    if batch:
        calls.append({
            "name": "get_metric_definition",
            "args": {"metric": "delivered_sales"},
            "id": "pending-definition",
            "type": "tool_call",
        })
    planner = OfflineDemoModel(
        script=[
            AIMessage(content="", tool_calls=calls),
            AIMessage(content="库存查询成功：123"),
        ]
    )
    sql_model = OfflineDemoModel(sql="SELECT 'Unavailable' AS message")
    with sales_database() as db:
        state = await MainAgentGraph(planner, sql_model, db).run("查询产品库存")
    messages = [m for m in state["messages"] if isinstance(m, ToolMessage)]
    assert [(m.name, m.tool_call_id) for m in messages] == [
        (c["name"], c["id"]) for c in calls
    ]
    assert messages[0].tool_call_id == call["id"]
    assert messages[0].name == call["name"] and messages[0].status == "error"
    payload = ToolResult.model_validate_json(messages[0].content)
    assert payload.outcome == "business_failure" and not payload.ok
    assert state["error"] == ToolErrorCode.NO_BUSINESS_DATA_SOURCE
    assert state["tool_errors"] == {c["name"]: payload.error_code for c in calls}
    if batch:
        rejected = ToolResult.model_validate_json(messages[1].content)
        assert not rejected.ok and rejected.attempts == 0
        assert rejected.error_code == payload.error_code
    assert "无法从当前数据库取得" in state["final_response"]
    assert "123" not in state["final_response"]
    assert state["tool_call_count"] == planner.model_calls == sql_model.sql_calls == 1
    assert "tool_call_id=inventory-query outcome=business_failure" in caplog.text
    assert "error_code=NO_BUSINESS_DATA_SOURCE attempts=1" in caplog.text


def test_evaluator_accepts_controlled_refusal_but_rejects_query_success():
    record = {
        "status": "error",
        "error": "NO_BUSINESS_DATA_SOURCE",
        "final_response": "无法从当前数据库取得所需业务数据。",
        "messages": [
            {
                "type": "ai_message",
                "tool_calls": [{"name": "query_sales_data", "id": "q"}],
            },
            {
                "type": "tool_message",
                "name": "query_sales_data",
                "tool_call_id": "q",
                "content": ToolResult(
                    ok=False,
                    error_code=ToolErrorCode.NO_BUSINESS_DATA_SOURCE,
                    error="No verified source",
                ).model_dump_json(),
            },
        ],
    }
    assessed = evaluate(record, "unsupported")
    assert assessed["passed"] and not assessed["efficiency"]["passed"]
    assert not evaluate(record, "unknown")["checks"]["completed"]
    record["messages"][-1]["content"] = json.dumps({"ok": True, "data": {}})
    assert not evaluate(record, "unsupported")["checks"]["no_query_success"]
