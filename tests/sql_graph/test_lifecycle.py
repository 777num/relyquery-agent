"""Exercise real SQL and the lazy optional-visualization boundary offline."""

import ast
from unittest.mock import AsyncMock

from data_agent.legacy import executors
from data_agent.legacy.visualization import VisualizationNode
from data_agent.runtime.database import sales_database
from data_agent.runtime.mock_models import OfflineDemoModel
from data_agent.shared.configuration import DataAgentConfig
from data_agent.sql_graph.graph import SQLAgentGraph


async def test_plain_sql_never_initializes_visualization_executor(monkeypatch):
    def forbidden_executor():
        raise AssertionError("Ordinary SQL must not initialize a code executor")

    monkeypatch.setattr(executors, "create_executor", forbidden_executor)
    with sales_database() as db:
        graph = SQLAgentGraph(
            OfflineDemoModel(sql="SELECT COUNT(*) FROM orders"),
            db,
            DataAgentConfig(name="orders"),
        )
        output = await graph.compile().ainvoke(
            {"question": "Count orders", "datasource_name": "orders"},
            config={"configurable": {"thread_id": "plain-sql"}},
        )
    assert not output.get("error")
    assert ast.literal_eval(output["result"].rows[0][0]) == [(208,)]


async def test_optional_executor_is_created_only_when_visual_node_runs(monkeypatch):
    calls = []

    def executor():
        calls.append("create")
        return object()

    offline_visualization = AsyncMock(
        return_value={"visualization_error": "offline boundary verified"}
    )

    monkeypatch.setattr(executors, "create_executor", executor)
    monkeypatch.setattr(
        VisualizationNode, "generate_visualization", offline_visualization
    )
    with sales_database() as db:
        graph = SQLAgentGraph(OfflineDemoModel(), db, DataAgentConfig(name="orders"))
        assert calls == []
        result = await graph._visualize({"question": "chart"})
    offline_visualization.assert_awaited_once()
    assert calls == ["create"]
    assert result["visualization_error"] == "offline boundary verified"
