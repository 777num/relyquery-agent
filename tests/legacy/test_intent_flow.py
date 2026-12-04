"""Observe one real DataAgentFlow run with deterministic LLM outputs."""

import ast
from unittest.mock import AsyncMock, Mock

from langchain_community.utilities.sql_database import SQLDatabase
from langchain_core.messages import AIMessage
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from data_agent.shared.configuration import (
    AgentConfig,
    ColumnSchema,
    DataAgentConfig,
    IntentDetectionConfig,
    TableSchema,
)
from data_agent.legacy.intent_flow import DataAgentFlow
from data_agent.sql_graph.outputs import ResponseGeneratorOutput, SQLGeneratorOutput

QUESTION = "查询所有订单的总销售额"
SQL = "SELECT SUM(total_amount) AS total_sales FROM orders"
ANSWER = "总销售额为 30。"
OBSERVED_NODES = (
    "intent_detection",
    "query_rewrite",
    "generate_sql",
    "validate_sql",
    "execute_query",
    "generate_response",
)
IMPORTANT_FIELDS = (
    "question",
    "datasource_name",
    "rewritten_question",
    "generated_sql",
    "validation_result",
    "result",
    "final_response",
)


@pytest.mark.asyncio
async def test_full_request_observation(monkeypatch):  # noqa: PLR0914
    # StaticPool and check_same_thread=False keep the same in-memory DB usable
    # when LangGraph executes synchronous nodes in worker threads.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE orders (id INTEGER PRIMARY KEY, total_amount INTEGER)"
                )
            )
            connection.execute(
                text("INSERT INTO orders (id, total_amount) VALUES (1, 10), (2, 20)")
            )
        shared_db = SQLDatabase(engine, include_tables=["orders"])

        intent_llm = Mock()
        intent_llm.invoke.side_effect = [
            AIMessage(content="orders"),
            AIMessage(content=QUESTION),
        ]

        sql_runnable = Mock()
        sql_runnable.ainvoke = AsyncMock(
            return_value=SQLGeneratorOutput(
                thinking="Sum all order amounts.",
                sql_query=SQL,
                explanation="Total of total_amount in orders.",
                visualization_requested=False,
            )
        )
        response_runnable = Mock()
        response_runnable.invoke.return_value = ResponseGeneratorOutput(response=ANSWER)
        data_llm = Mock()
        data_llm.with_structured_output.side_effect = lambda schema: {
            SQLGeneratorOutput: sql_runnable,
            ResponseGeneratorOutput: response_runnable,
        }[schema]

        get_llm = Mock(side_effect=[intent_llm, data_llm])
        monkeypatch.setattr("data_agent.legacy.intent_flow.get_llm", get_llm)

        config = AgentConfig(
            intent_detection=IntentDetectionConfig(
                system_prompt="Choose one agent from:\n{agent_descriptions}"
            ),
            data_agents=[
                DataAgentConfig(
                    name="orders",
                    description="Order sales data",
                    table_schemas=[
                        TableSchema(
                            name="orders",
                            columns=[
                                ColumnSchema(name="id", data_type="INTEGER"),
                                ColumnSchema(name="total_amount", data_type="INTEGER"),
                            ],
                        )
                    ],
                )
            ],
        )
        flow = DataAgentFlow(config=config, shared_db=shared_db)

        observed = []
        # Task-result events retain validation_result, which the subgraph's
        # OutputState filters out of ordinary "updates" events.
        async for namespace, event in flow._graph.astream(
            {"question": QUESTION, "datasource_name": ""},
            {"configurable": {"thread_id": "full-request-observation"}},
            stream_mode="tasks",
            subgraphs=True,
        ):
            node = event.get("name")
            values = event.get("result")
            if node not in OBSERVED_NODES or not isinstance(values, dict) or not values:
                continue
            observed.append((namespace, node, values))
            important = {
                key: value.model_dump() if hasattr(value, "model_dump") else value
                for key in IMPORTANT_FIELDS
                if (value := values.get(key)) is not None
            }
            scope = "outer" if not namespace else "orders subgraph"
            print(f"{scope}/{node}: {important}")  # noqa: T201 - observation log

        assert [node for _, node, _ in observed] == list(OBSERVED_NODES)
        assert all(not namespace for namespace, _, _ in observed[:2])
        assert all(namespace for namespace, _, _ in observed[2:])
        updates = {node: values for _, node, values in observed}
        assert updates["intent_detection"]["datasource_name"] == "orders"
        assert updates["query_rewrite"]["rewritten_question"] == QUESTION
        assert updates["generate_sql"]["generated_sql"] == SQL
        assert updates["validate_sql"]["validation_result"].is_valid is True
        assert not updates["validate_sql"]["error"]
        assert "SUM(total_amount)" in updates["validate_sql"]["generated_sql"]

        # The real execute_query node wraps SQLDatabase.run()'s text result.
        query_result = updates["execute_query"]["result"]
        assert query_result.metadata == {"raw": True}
        assert ast.literal_eval(query_result.rows[0][0]) == [(30,)]
        assert updates["generate_response"]["final_response"] == ANSWER
        assert get_llm.call_count == 2
        intent_llm.invoke.assert_called()
        sql_runnable.ainvoke.assert_awaited_once()
        response_runnable.invoke.assert_called_once()
    finally:
        engine.dispose()
