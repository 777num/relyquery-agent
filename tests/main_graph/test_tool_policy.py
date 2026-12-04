"""Reliability tests with real SQLite failures and scripted language models."""

# ruff: noqa: RUF001, RUF003 -- Chinese teaching notes use Chinese punctuation.

from contextlib import closing, contextmanager
import json
import socket
import sqlite3

from langchain_community.utilities.sql_database import SQLDatabase
from langchain_core.messages import AIMessage, ToolMessage
import pytest
from sqlalchemy import URL, create_engine, event

from data_agent.main_graph import MainAgentGraph
from data_agent.main_graph.contracts import ToolErrorCode, ToolResult
from data_agent.runtime.database import ORDERS_DATA_PATH, sales_database
from data_agent.runtime.mock_models import OfflineDemoModel

QUESTION = "按照已交付订单口径，统计总销售额，并说明口径。"


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        monkeypatch.setenv(name, "false")
    connect = socket.socket.connect

    def local_connections_only(sock, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)
        raise AssertionError("External network connections are forbidden")

    monkeypatch.setattr(socket.socket, "connect", local_connections_only)


@pytest.fixture
def db():
    with sales_database() as database:
        yield database


@pytest.fixture
def file_db(tmp_path):
    """Two actual SQLite connections are needed to reproduce SQLITE_BUSY."""
    path = tmp_path / "orders.sqlite"
    orders = json.loads(ORDERS_DATA_PATH.read_text(encoding="utf-8"))["orders"]
    with closing(sqlite3.connect(path)) as seed:
        seed.execute(
            "CREATE TABLE orders (order_id TEXT PRIMARY KEY, customer_id TEXT, order_date TEXT, total_amount NUMERIC, status TEXT)"
        )
        seed.executemany(
            "INSERT INTO orders VALUES (:order_id, :customer_id, :order_date, :total_amount, :status)",
            orders,
        )
        seed.commit()
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        connect_args={"timeout": 0.01, "check_same_thread": False},
    )

    def read_only(connection, _record):
        connection.execute("PRAGMA query_only = ON")

    event.listen(engine, "connect", read_only)
    try:
        yield (
            SQLDatabase(engine, include_tables=["orders"], sample_rows_in_table_info=0),
            path,
        )
    finally:
        engine.dispose()


@contextmanager
def exclusive_lock(path):
    with closing(sqlite3.connect(path, check_same_thread=False)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        try:
            yield writer
        finally:
            writer.rollback()


def capture_statements(db):
    statements = []

    def capture(_connection, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(db._engine, "before_cursor_execute", capture)
    return statements


def request(name, args, call_id):
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def model_calls(*calls):
    return AIMessage(content="", tool_calls=list(calls))


def results(state):
    messages = [
        message for message in state["messages"] if isinstance(message, ToolMessage)
    ]
    # 每个模型已发出的调用，包含拒绝执行的调用，都必须有且仅有一个对应结果。
    expected = [
        (call["name"], call["id"])
        for message in state["messages"]
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]
    assert [(message.name, message.tool_call_id) for message in messages] == expected
    return [ToolResult.model_validate_json(message.content) for message in messages]


@pytest.mark.asyncio
async def test_real_sqlite_lock_recovers_with_one_same_sql_retry(file_db):
    db, path = file_db
    planner, sql_model = OfflineDemoModel(), OfflineDemoModel()
    agent = MainAgentGraph(planner, sql_model, db)
    statements = capture_statements(db)
    native_errors = []
    with exclusive_lock(path) as writer:

        def release_after_real_error(context):
            native_errors.append(context.original_exception)
            writer.rollback()  # 第一次真实锁异常发生之后才解除锁，没有伪造 SQL 返回值。

        event.listen(db._engine, "handle_error", release_after_real_error)
        state = await agent.run(QUESTION)
    query = results(state)[-1]
    assert len(native_errors) == 1
    assert native_errors[0].sqlite_errorcode == sqlite3.SQLITE_BUSY
    assert query.ok and query.attempts == 2 and query.outcome == "success"
    assert query.data["rows"] == [[31377.76]]
    assert statements.count(query.data["sql"]) == 2
    assert sql_model.sql_calls == 1  # 重试没有再次调用模型生成 SQL。
    assert state["tool_call_count"] == 2 and state["error"] is None
    assert "31377.76" in state["final_response"]


@pytest.mark.asyncio
async def test_persistent_real_lock_stops_after_two_attempts(file_db, caplog):
    db, path = file_db
    planner, sql_model = OfflineDemoModel(), OfflineDemoModel()
    statements = capture_statements(db)
    agent = MainAgentGraph(planner, sql_model, db)
    with exclusive_lock(path):
        state = await agent.run(QUESTION)
    query = results(state)[-1]
    assert not query.ok and query.error_code == ToolErrorCode.SQL_TRANSIENT_ERROR
    assert query.outcome == "execution_error" and query.attempts == 2
    assert statements.count(query.data["sql"]) == 2
    assert sql_model.sql_calls == 1 and planner.model_calls == 2
    assert state["error"] == "SQL_TRANSIENT_ERROR"
    assert "31377.76" not in state["final_response"]
    assert (
        "tool=query_sales_data tool_call_id=query-1 outcome=execution_error error_code=SQL_TRANSIENT_ERROR attempts=2"
        in caplog.text
    )


@pytest.mark.asyncio
async def test_volatile_select_is_not_retried_even_when_database_is_locked(file_db):
    db, path = file_db
    sql_model = OfflineDemoModel(sql="SELECT random() FROM orders")
    agent = MainAgentGraph(OfflineDemoModel(), sql_model, db)
    statements = capture_statements(db)
    with exclusive_lock(path):
        state = await agent.run(QUESTION)
    query = results(state)[-1]
    assert query.error_code == ToolErrorCode.SQL_TRANSIENT_ERROR and query.attempts == 1
    assert statements.count(query.data["sql"]) == 1


@pytest.mark.asyncio
async def test_sql_error_is_not_retried_and_cannot_be_reported_as_success(db, caplog):
    planner = OfflineDemoModel(
        script=[
            model_calls(request("query_sales_data", {"question": QUESTION}, "bad-sql")),
            AIMessage(content="成功，销售额为 31377.76。"),
        ]
    )
    sql_model = OfflineDemoModel(sql="SELECT nonexistent_field FROM orders")
    statements = capture_statements(db)
    state = await MainAgentGraph(planner, sql_model, db).run(QUESTION)
    query = results(state)[0]
    assert query.error_code == ToolErrorCode.SQL_ERROR and query.attempts == 1
    assert query.outcome == "business_failure"
    assert statements.count(query.data["sql"]) == 1 and sql_model.sql_calls == 1
    assert state["error"] == "SQL_ERROR"
    assert "31377.76" not in state["final_response"]
    assert state["messages"][-1].content == state["final_response"]
    assert (
        "tool=query_sales_data tool_call_id=bad-sql outcome=business_failure error_code=SQL_ERROR attempts=1"
        in caplog.text
    )
    assert "Retrying read-only" not in caplog.text


@pytest.mark.asyncio
async def test_real_sqlite_authorization_failure_is_not_retried(db):
    planner, sql_model = OfflineDemoModel(), OfflineDemoModel()
    agent = MainAgentGraph(planner, sql_model, db)
    statements = capture_statements(db)

    def deny_amount_read(action, table, column, _database, _source):
        if (
            action == sqlite3.SQLITE_READ
            and table == "orders"
            and column == "total_amount"
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with db._engine.connect() as connection:
        native = connection.connection.driver_connection
        native.set_authorizer(deny_amount_read)
        try:
            state = await agent.run(QUESTION)
        finally:
            native.set_authorizer(None)
    query = results(state)[-1]
    assert (
        query.error_code == ToolErrorCode.SQL_PERMISSION_DENIED and query.attempts == 1
    )
    assert query.outcome == "business_failure"
    assert statements.count(query.data["sql"]) == 1
    assert planner.model_calls == 2 and sql_model.sql_calls == 1
    assert state["error"] == "SQL_PERMISSION_DENIED"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,args",
    [
        ("get_metric_definition", {}),
        ("query_sales_data", {"question": "  "}),
    ],
)
async def test_invalid_arguments_never_enter_the_sql_graph(db, name, args):
    planner = OfflineDemoModel(
        script=[
            model_calls(request(name, args, "invalid")),
            AIMessage(content="成功。"),
        ]
    )
    sql_model = OfflineDemoModel()
    state = await MainAgentGraph(planner, sql_model, db).run(QUESTION)
    result = results(state)[0]
    assert result.error_code == ToolErrorCode.INVALID_TOOL_ARGUMENTS
    assert result.outcome == "business_failure" and result.attempts == 0
    assert sql_model.sql_calls == 0 and state["tool_call_count"] == 1
    assert "INVALID_TOOL_ARGUMENTS" in state["final_response"]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["exception", "invalid_result", "wrong_id"])
async def test_unexpected_tool_failure_does_not_lose_other_call_ids(
    db, monkeypatch, fault
):
    planner = OfflineDemoModel(
        script=[
            model_calls(
                request(
                    "get_metric_definition", {"metric": "delivered_sales"}, "broken"
                ),
                request("query_sales_data", {"question": QUESTION}, "query"),
            ),
            AIMessage(content="全部成功。"),
        ]
    )
    agent = MainAgentGraph(planner, OfflineDemoModel(), db)

    def broken_definition(metric):
        del metric
        if fault == "exception":
            raise RuntimeError("Injected tool dependency failure")
        if fault == "wrong_id":
            return ToolMessage(
                content=ToolResult(ok=True, data={}).model_dump_json(),
                name="get_metric_definition",
                tool_call_id="wrong-id",
            )
        return "not valid JSON"

    monkeypatch.setattr(
        agent._tools_by_name["get_metric_definition"], "func", broken_definition
    )
    state = await agent.run(QUESTION)
    failed, query = results(state)
    assert failed.error_code == ToolErrorCode.TOOL_EXECUTION_ERROR
    assert failed.outcome == "execution_error" and failed.attempts == 1
    assert query.ok and query.data["rows"] == [[31377.76]]
    assert state["error"] == "TOOL_EXECUTION_ERROR" and state["tool_call_count"] == 2
    assert "全部成功" not in state["final_response"]


@pytest.mark.asyncio
async def test_batch_respects_remaining_budget_and_replies_to_every_id(db):
    planner = OfflineDemoModel(
        script=[
            model_calls(
                request("get_metric_definition", {"metric": "delivered_sales"}, "seed")
            ),
            model_calls(
                request(
                    "get_metric_definition", {"metric": "delivered_sales"}, "allowed"
                ),
                request("query_sales_data", {"question": QUESTION}, "denied"),
            ),
        ]
    )
    sql_model = OfflineDemoModel()
    state = await MainAgentGraph(planner, sql_model, db, max_tool_calls=2).run(QUESTION)
    responses = results(state)
    assert [result.ok for result in responses] == [True, True, False]
    assert responses[-1].error_code == ToolErrorCode.TOOL_CALL_LIMIT
    assert responses[-1].attempts == 0
    assert state["tool_call_count"] == 2 and sql_model.sql_calls == 0
    assert planner.model_calls == 2


@pytest.mark.asyncio
async def test_inner_budget_exhaustion_rejects_remaining_batch_calls(db):
    planner = OfflineDemoModel(
        script=[
            model_calls(
                request("query_sales_data", {"question": QUESTION}, "empty"),
                request(
                    "get_metric_definition", {"metric": "delivered_sales"}, "pending"
                ),
            )
        ]
    )
    state = await MainAgentGraph(
        planner, OfflineDemoModel(sql=""), db, sql_recursion_limit=8
    ).run(QUESTION)
    first, pending = results(state)
    assert first.error_code == pending.error_code == ToolErrorCode.SQL_RECURSION_LIMIT
    assert first.attempts == 1 and pending.attempts == 0
    assert state["tool_call_count"] == 1 and planner.model_calls == 1
    assert state["error"] == "SQL_RECURSION_LIMIT"


@pytest.mark.asyncio
async def test_outer_budget_exhaustion_replies_to_all_pending_ids(db):
    planner = OfflineDemoModel(
        script=[
            model_calls(
                request(
                    "get_metric_definition", {"metric": "delivered_sales"}, "first"
                ),
                request("query_sales_data", {"question": QUESTION}, "second"),
            )
        ]
    )
    sql_model = OfflineDemoModel()
    state = await MainAgentGraph(planner, sql_model, db, recursion_limit=1).run(
        QUESTION
    )
    responses = results(state)
    assert all(
        result.error_code == ToolErrorCode.GRAPH_RECURSION_LIMIT
        and result.attempts == 0
        for result in responses
    )
    assert state["tool_call_count"] == sql_model.sql_calls == 0


@pytest.mark.asyncio
async def test_unrelated_tool_success_does_not_clear_a_sql_failure(db):
    planner = OfflineDemoModel(
        script=[
            model_calls(request("query_sales_data", {"question": QUESTION}, "bad")),
            model_calls(
                request(
                    "get_metric_definition", {"metric": "delivered_sales"}, "definition"
                )
            ),
            AIMessage(content="成功，销售额为 31377.76。"),
        ]
    )
    state = await MainAgentGraph(
        planner, OfflineDemoModel(sql="SELECT nonexistent_field FROM orders"), db
    ).run(QUESTION)
    assert not results(state)[0].ok and results(state)[1].ok
    assert state["tool_errors"] == {"query_sales_data": "SQL_ERROR"}
    assert state["error"] == "SQL_ERROR" and "31377.76" not in state["final_response"]


@pytest.mark.asyncio
async def test_correcting_the_same_tool_can_resolve_a_business_failure(db):
    planner = OfflineDemoModel(
        script=[
            model_calls(request("get_metric_definition", {"metric": "missing"}, "bad")),
            model_calls(
                request("get_metric_definition", {"metric": "delivered_sales"}, "fixed")
            ),
            AIMessage(content="已获取正确口径。"),
        ]
    )
    state = await MainAgentGraph(planner, OfflineDemoModel(), db).run(QUESTION)
    assert not results(state)[0].ok and results(state)[1].ok
    assert state["tool_errors"] == {} and state["error"] is None
    assert state["final_response"] == "已获取正确口径。"
