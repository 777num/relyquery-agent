"""Bounded model/tool loop, independent of the original DataAgentFlow."""

# ruff: noqa: RUF001, RUF003 -- Chinese teaching notes use Chinese punctuation.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from uuid import uuid4

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
)
from langchain_core.runnables import (
    RunnableConfig,  # noqa: TC002 - inspected by LangGraph
)
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph

from data_agent.main_graph.contracts import TERMINAL_ERRORS, ToolErrorCode, ToolResult
from data_agent.main_graph.nodes import (
    MainNodes,
    log_tool_result,
    make_tool_error_message,
)
from data_agent.main_graph.state import MainState
from data_agent.main_graph.tools import create_sales_tools

if TYPE_CHECKING:
    from langchain_community.utilities.sql_database import SQLDatabase
    from langchain_core.language_models import BaseChatModel

logger = logging.getLogger(__name__)


class MainAgentGraph:
    """Run the model/tool loop; read methods from top to bottom."""

    def __init__(  # noqa: PLR0913 - injected dependencies and explicit execution limits
        self,
        planner_llm: BaseChatModel,
        sql_llm: BaseChatModel,
        db: SQLDatabase,
        *,
        max_tool_calls: int = 4,
        recursion_limit: int = 12,
        sql_recursion_limit: int = 16,
    ) -> None:
        if min(max_tool_calls, recursion_limit, sql_recursion_limit) < 1:
            raise ValueError("Tool and graph limits must be positive")
        self.max_tool_calls = max_tool_calls
        self.recursion_limit = recursion_limit
        self.tools = create_sales_tools(
            sql_llm, db, sql_recursion_limit=sql_recursion_limit
        )
        self._tools_by_name = {tool.name: tool for tool in self.tools}
        # bind_tools 给模型工具名称、说明和参数 Schema；不在这里固定调用顺序。
        self._model = planner_llm.bind_tools(self.tools)

        self.nodes = MainNodes(self._model, self._tools_by_name, self.max_tool_calls)

        graph = StateGraph(MainState)
        graph.add_node("model", self.nodes.call_model)
        graph.add_node("tools", self.nodes.call_tools)
        graph.add_edge(START, "model")
        graph.add_conditional_edges(
            "model", self._route_after_model, {"tools": "tools", "end": END}
        )
        graph.add_conditional_edges(
            "tools", self._route_after_tools, {"model": "model", "end": END}
        )
        self.graph = graph.compile(name="reliable_data_agent")

    async def run(self, question: str, *, callbacks: list | None = None) -> MainState:
        """Run a fresh conversation, retaining the last state if recursion stops it."""
        if not question.strip():
            raise ValueError("question must not be blank")
        state: MainState = {
            "question": question,
            "messages": [HumanMessage(content=question)],
            "tool_call_count": 0,
            "final_response": "",
            "error": None,
            "tool_errors": {},
        }
        config: RunnableConfig = {
            "recursion_limit": self.recursion_limit,
            "configurable": {"thread_id": uuid4().hex},
            "callbacks": callbacks or [],
        }
        try:
            async for snapshot in self.graph.astream(
                state, config, stream_mode="values"
            ):
                state = snapshot
        except GraphRecursionError:
            state["error"] = ToolErrorCode.GRAPH_RECURSION_LIMIT
            state["final_response"] = "请求未完成：LangGraph 步数已达到上限。"
            last = state["messages"][-1]
            if isinstance(last, AIMessage):
                for call in last.tool_calls:
                    message = make_tool_error_message(
                        call,
                        ToolErrorCode.GRAPH_RECURSION_LIMIT,
                        state["final_response"],
                    )
                    state["messages"].append(message)
                    state["tool_errors"][call["name"]] = (
                        ToolErrorCode.GRAPH_RECURSION_LIMIT
                    )
                    log_tool_result(
                        message, ToolResult.model_validate_json(message.content)
                    )
        return state

    @staticmethod
    def _route_after_model(state: MainState) -> str:
        return "tools" if state["messages"][-1].tool_calls else "end"

    @staticmethod
    def _route_after_tools(state: MainState) -> str:
        return "end" if state["error"] in TERMINAL_ERRORS else "model"


# Error messages and logging are implementation details of the loop above.
