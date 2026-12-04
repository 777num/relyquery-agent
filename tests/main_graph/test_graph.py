"""Exercise real tools and SQL; only the language model is scripted."""

# ruff: noqa: RUF001, RUF003 -- Chinese teaching notes use Chinese punctuation.

from decimal import Decimal
import json
import socket

from langchain_core.messages import AIMessage, ToolMessage
import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from data_agent.main_graph import MainAgentGraph
from data_agent.main_graph.contracts import ToolResult
from data_agent.runtime.database import ORDERS_DATA_PATH, sales_database
from data_agent.runtime.mock_models import OfflineDemoModel

QUESTION = "按照已交付订单口径，统计总销售额，并说明口径。"


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        monkeypatch.setenv(name, "false")

    original_connect = socket.socket.connect

    def block_network(sock, address):
        # Windows ProactorEventLoop 用本机 socket pair 唤醒自己，需允许环回连接。
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return original_connect(sock, address)
        raise AssertionError("Network access is forbidden in offline tests")

    monkeypatch.setattr(socket.socket, "connect", block_network)


@pytest.fixture
def db():
    with sales_database() as database:
        yield database


def request(name, args, call_id):
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": args,
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def tool_messages(state):
    return [
        message for message in state["messages"] if isinstance(message, ToolMessage)
    ]


@pytest.mark.asyncio
async def test_delivered_sales_end_to_end_with_scripted_llm(db):
    planner, sql_model = OfflineDemoModel(), OfflineDemoModel()
    agent = MainAgentGraph(planner, sql_model, db)
    executed_sql = []

    def capture_sql(
        _connection, _cursor, statement, _parameters, _context, _executemany
    ):
        executed_sql.append(statement)

    event.listen(db._engine, "before_cursor_execute", capture_sql)
    state = await agent.run(QUESTION)
    messages = tool_messages(state)
    assert planner.bound_tool_names == ["get_metric_definition", "query_sales_data"]
    assert [message.name for message in messages] == planner.bound_tool_names
    call_ids = [
        call["id"]
        for message in state["messages"]
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]
    assert (
        [message.tool_call_id for message in messages]
        == call_ids
        == ["metric-1", "query-1"]
    )
    definition, query = [
        ToolResult.model_validate_json(message.content) for message in messages
    ]
    assert definition.ok and query.ok
    assert definition.data["filter"] == "status = 'delivered'"
    assert "SUM(total_amount)" in definition.data["sql"]
    query_call = next(
        call
        for message in state["messages"]
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call["name"] == "query_sales_data"
    )
    assert definition.data["filter"] in query_call["args"]["question"]
    assert sql_model.last_sql_messages[-1].content == query_call["args"]["question"]
    assert "CREATE TABLE orders" in sql_model.last_sql_messages[0].content
    assert query.data["sql"] in executed_sql  # 证明这个 SQL 到达了真实 SQLite 驱动。
    assert "WHERE status = 'delivered'" in query.data["sql"]
    assert "LIMIT 10000" in query.data["sql"]
    rows = json.loads(ORDERS_DATA_PATH.read_text(encoding="utf-8"))["orders"]
    expected = sum(
        (
            Decimal(str(row["total_amount"]))
            for row in rows
            if row["status"] == "delivered"
        ),
        Decimal(0),
    )
    assert expected == Decimal("31377.76")
    assert Decimal(str(query.data["rows"][0][0])) == expected
    assert query.data["row_count"] == 1
    assert str(expected) in state["final_response"]
    assert "已交付" in state["final_response"]
    assert state["tool_call_count"] == 2 and state["error"] is None
    assert planner.model_calls == 3
    assert sql_model.sql_calls == sql_model.response_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "script,expected_tools",
    [
        ([AIMessage(content="无需查询。")], []),
        (
            [
                request("get_metric_definition", {"metric": "delivered_sales"}, "one"),
                AIMessage(content="口径已获取。"),
            ],
            ["get_metric_definition"],
        ),
        (
            [
                request(
                    "query_sales_data", {"question": "仅查询已交付订单销售额"}, "one"
                ),
                AIMessage(content="查询已完成。"),
            ],
            ["query_sales_data"],
        ),
    ],
)
async def test_model_can_choose_zero_or_one_tool(db, script, expected_tools):
    state = await MainAgentGraph(
        OfflineDemoModel(script=script), OfflineDemoModel(), db
    ).run(QUESTION)
    assert [message.name for message in tool_messages(state)] == expected_tools
    assert state["tool_call_count"] == len(expected_tools)
    assert state["error"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,args,code",
    [
        ("get_metric_definition", {}, "INVALID_TOOL_ARGUMENTS"),
        ("get_metric_definition", {"metric": "unknown"}, "UNKNOWN_METRIC"),
        ("unknown_tool", {}, "UNKNOWN_TOOL"),
    ],
)
async def test_tool_errors_have_matching_ids(db, name, args, code):
    planner = OfflineDemoModel(
        script=[request(name, args, "bad-call"), AIMessage(content="请求失败。")]
    )
    state = await MainAgentGraph(planner, OfflineDemoModel(), db).run(QUESTION)
    message = tool_messages(state)[0]
    assert message.tool_call_id == "bad-call" and message.status == "error"
    assert ToolResult.model_validate_json(message.content).error_code == code
    assert state["error"] == code


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sql,code",
    [
        ("SELECT nonexistent_field FROM orders", "SQL_ERROR"),
        ("", "SQL_RECURSION_LIMIT"),
    ],
)
async def test_original_sql_failures_return_tool_errors(db, sql, code):
    agent = MainAgentGraph(
        OfflineDemoModel(), OfflineDemoModel(sql=sql), db, sql_recursion_limit=8
    )
    state = await agent.run(QUESTION)
    result = ToolResult.model_validate_json(tool_messages(state)[-1].content)
    assert not result.ok and result.error_code == code
    assert "请求未完成" in state["final_response"]


@pytest.mark.asyncio
async def test_tool_budget_stops_repeated_calls(db):
    planner = OfflineDemoModel(
        script=[
            request("get_metric_definition", {"metric": "delivered_sales"}, f"call-{i}")
            for i in range(3)
        ]
    )
    state = await MainAgentGraph(planner, OfflineDemoModel(), db, max_tool_calls=1).run(
        QUESTION
    )
    assert state["error"] == "TOOL_CALL_LIMIT"
    assert state["tool_call_count"] == 1 and planner.model_calls == 2
    assert [message.tool_call_id for message in tool_messages(state)] == [
        "call-0",
        "call-1",
    ]


@pytest.mark.asyncio
async def test_batch_cannot_bypass_tool_budget(db):
    calls = [
        request(
            "get_metric_definition", {"metric": "delivered_sales"}, "first"
        ).tool_calls[0],
        request("query_sales_data", {"question": QUESTION}, "second").tool_calls[0],
    ]
    sql_model = OfflineDemoModel()
    planner = OfflineDemoModel(script=[AIMessage(content="", tool_calls=calls)])
    state = await MainAgentGraph(planner, sql_model, db, max_tool_calls=1).run(QUESTION)
    assert state["error"] == "TOOL_CALL_LIMIT" and state["tool_call_count"] == 1
    assert sql_model.sql_calls == 0
    assert [message.tool_call_id for message in tool_messages(state)] == [
        "first",
        "second",
    ]


@pytest.mark.asyncio
async def test_outer_recursion_limit_is_explicit(db):
    state = await MainAgentGraph(
        OfflineDemoModel(), OfflineDemoModel(), db, recursion_limit=1
    ).run(QUESTION)
    assert state["error"] == "GRAPH_RECURSION_LIMIT"
    assert state["tool_call_count"] == 0
    assert tool_messages(state)[0].tool_call_id == "metric-1"


def test_local_demo_database_rejects_writes(db):
    with pytest.raises(OperationalError, match="readonly"):
        db.run("DELETE FROM orders")
    assert db.run("SELECT COUNT(*) FROM orders") == "[(208,)]"
