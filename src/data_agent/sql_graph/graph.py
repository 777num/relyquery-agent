"""SQL subgraph assembly, routing and compilation.
Adapted from eosho/langchain_data_agent, MIT, Copyright (c) 2025 Ernest Oshokoya.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, StateGraph

from data_agent.sql_graph.nodes import SQLNodes
from data_agent.sql_graph.state import InputState, OutputState, SQLState

if TYPE_CHECKING:
    from langchain_community.utilities.sql_database import SQLDatabase
    from langchain_core.language_models import BaseChatModel
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.graph.state import CompiledStateGraph

    from data_agent.legacy.adapters.azure.cosmos import CosmosAdapter
    from data_agent.shared.configuration import DataAgentConfig
logger = logging.getLogger(__name__)


def create_sql_graph(
    llm: BaseChatModel,
    datasource: SQLDatabase | CosmosAdapter,
    config: DataAgentConfig,
    max_retries: int = 3,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Create a data agent graph for any supported datasource.

    This is a convenience function that wraps SQLAgentGraph.

    Args:
        llm: Language model for SQL and response generation.
        datasource: SQLDatabase or CosmosAdapter instance.
        config: Data agent configuration with schema and prompts.
        max_retries: Maximum SQL generation retry attempts.
        checkpointer: Optional checkpointer for conversation persistence.

    Returns:
        Compiled StateGraph instance ready for invocation.
    """
    return SQLAgentGraph(llm, datasource, config, max_retries).compile(
        checkpointer=checkpointer
    )


class SQLAgentGraph:
    """LangGraph pipeline for NL2SQL query generation and execution.

    This class encapsulates the graph construction logic for the data agent,
    handling SQL generation, validation, execution, and response generation.

    Attributes:
        llm: Language model for SQL and response generation.
        datasource: SQLDatabase or CosmosAdapter instance.
        config: Data agent configuration with schema and prompts.
        max_retries: Maximum SQL generation retry attempts.
    """

    def __init__(
        self,
        llm: BaseChatModel,
        datasource: SQLDatabase | CosmosAdapter,
        config: DataAgentConfig,
        max_retries: int = 3,
    ) -> None:
        """Initialize the data agent graph.

        Args:
            llm: Language model for SQL and response generation.
            datasource: SQLDatabase or CosmosAdapter instance.
            config: Data agent configuration with schema and prompts.
            max_retries: Maximum SQL generation retry attempts.
        """
        self.llm = llm
        self.datasource = datasource
        self.config = config
        self.max_retries = max_retries

        self._nodes = SQLNodes(llm, datasource, config, max_retries)

    def build(self) -> StateGraph:
        """Build the state graph without compiling.

        Returns:
            Uncompiled StateGraph instance.
        """
        graph = StateGraph(SQLState, input_schema=InputState, output_schema=OutputState)

        graph.add_node("generate_sql", self._nodes.generate_sql)
        graph.add_node("validate_sql", self._nodes.validate_sql)
        graph.add_node("retry_sql", self._nodes.retry_sql)
        graph.add_node("execute_query", self._nodes.execute_query)
        graph.add_node("generate_response", self._nodes.generate_response)
        graph.add_node("visualize_data", self._visualize)

        graph.set_entry_point("generate_sql")

        graph.add_edge("generate_sql", "validate_sql")
        graph.add_conditional_edges(
            "validate_sql",
            self._should_retry,
            {"retry": "retry_sql", "execute": "execute_query", "end": END},
        )
        graph.add_edge("retry_sql", "validate_sql")
        graph.add_conditional_edges(
            "execute_query",
            self._route_after_execute,
            {
                "error": END,
                "visualize": "visualize_data",
                "respond": "generate_response",
            },
        )
        graph.add_edge("visualize_data", "generate_response")
        graph.add_edge("generate_response", END)

        return graph

    def compile(
        self,
        checkpointer: BaseCheckpointSaver | None = None,
        name: str = "data_agent_graph",
    ) -> CompiledStateGraph:
        """Build and compile the state graph.

        Args:
            checkpointer: Optional checkpointer for conversation persistence.
            name: Name for the compiled graph.

        Returns:
            Compiled StateGraph instance ready for invocation.
        """
        graph = self.build()
        return graph.compile(name=name, checkpointer=checkpointer or InMemorySaver())

    @staticmethod
    def _should_retry(state: SQLState) -> str:
        """Determine if SQL generation should be retried.

        Args:
            state: Current agent state.

        Returns:
            'retry' if error is recoverable and retries remain.
            'execute' if no error (validation passed).
            'end' if max retries exceeded or unrecoverable error.
        """
        error = state.get("error")
        if not error:
            return "execute"
        if "failed after" in str(error) or "Max retries" in str(error):
            return "end"
        return "retry"

    @staticmethod
    def _route_after_execute(state: SQLState) -> str:
        """Route after query execution based on error and visualization request.

        Args:
            state: Current agent state.

        Returns:
            'error' if execution failed, 'visualize' if visualization requested, 'respond' otherwise.
        """
        if state.get("error"):
            return "error"
        if state.get("visualization_requested", False):
            return "visualize"
        return "respond"

    async def _visualize(self, state: SQLState) -> dict[str, Any]:
        """Load the upstream optional executor only when this node is requested."""
        from data_agent.legacy.executors import create_executor  # noqa: PLC0415
        from data_agent.legacy.visualization import VisualizationNode  # noqa: PLC0415

        return await VisualizationNode(
            self.llm, create_executor()
        ).generate_visualization(state)
