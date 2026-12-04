"""Scripted LLM substitute for offline demos and tests, not a live-model evaluation."""

# ruff: noqa: RUF001, RUF003 -- Chinese teaching notes use Chinese punctuation.

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,  # noqa: TC002 - RunnableLambda resolves hints
    HumanMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import Field

from data_agent.main_graph.tools import DELIVERED_SALES_SQL
from data_agent.sql_graph.outputs import ResponseGeneratorOutput, SQLGeneratorOutput

if TYPE_CHECKING:
    from collections.abc import Sequence

    from langchain_core.callbacks import CallbackManagerForLLMRun


def create_demo_models(
    question: str, scenario: str
) -> tuple[OfflineDemoModel, OfflineDemoModel]:
    """Select offline model scripts; the tools and database are never mocked."""
    planner, sql_model = OfflineDemoModel(), OfflineDemoModel()
    if scenario == "failure":
        # 只预设 Mock 模型输出；真实工具、SQL 子图和数据库执行都不替换。
        planner = OfflineDemoModel(
            script=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "query_sales_data",
                            "args": {"question": question},
                            "id": "unsupported-query",
                            "type": "tool_call",
                        }
                    ],
                )
            ]
        )
        sql_model = OfflineDemoModel(sql="SELECT NULL AS unavailable WHERE 0")

    return planner, sql_model


class OfflineDemoModel(BaseChatModel):
    """Supports the real bind_tools / invoke / ainvoke interfaces without networking."""

    sql: str = DELIVERED_SALES_SQL
    script: list[AIMessage] | None = None
    bound_tool_names: list[str] = Field(default_factory=list)
    model_calls: int = 0
    sql_calls: int = 0
    response_calls: int = 0
    last_sql_messages: list[BaseMessage] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "offline-reliable-demo"

    def bind_tools(
        self, tools: Sequence[Any], *, tool_choice: str | None = None, **kwargs: object
    ) -> OfflineDemoModel:
        del tool_choice, kwargs
        self.bound_tool_names = [tool.name for tool in tools]
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: object,
    ) -> ChatResult:
        del stop, run_manager, kwargs
        index = self.model_calls
        self.model_calls += 1
        response = (
            self.script[index] if self.script is not None else self._reply(messages)
        )
        return ChatResult(generations=[ChatGeneration(message=response)])

    @staticmethod
    def _reply(messages: list[BaseMessage]) -> AIMessage:
        results = [message for message in messages if isinstance(message, ToolMessage)]
        if not results:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "get_metric_definition",
                        "args": {"metric": "delivered_sales"},
                        "id": "metric-1",
                        "type": "tool_call",
                    }
                ],
            )
        payload = json.loads(results[-1].content)
        if not payload["ok"]:
            return AIMessage(content=f"请求未完成：{payload['error']}")
        if results[-1].name == "get_metric_definition":
            question = next(
                message.content
                for message in messages
                if isinstance(message, HumanMessage)
            )
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "query_sales_data",
                        "args": {
                            "question": f"{question} 统计条件：{payload['data']['filter']}；金额保留两位小数。"
                        },
                        "id": "query-1",
                        "type": "tool_call",
                    }
                ],
            )
        # 金额取自真实查询返回的 ToolMessage，没有在演示模型里硬编码答案。
        amount = payload["data"]["rows"][0][0]
        definitions = [
            json.loads(message.content)
            for message in results
            if message.name == "get_metric_definition"
        ]
        scope = (
            definitions[-1]["data"]["definition"]
            if definitions
            else "按问题指定口径统计。"
        )
        return AIMessage(content=f"已交付订单销售额为 {amount:.2f}。口径：{scope}")

    def with_structured_output(
        self, schema: dict | type, *, include_raw: bool = False, **kwargs: object
    ) -> RunnableLambda:
        del kwargs
        if include_raw:
            raise ValueError("The offline demo supports parsed outputs only")
        if schema is SQLGeneratorOutput:
            return RunnableLambda(self._sql_output)
        if schema is ResponseGeneratorOutput:
            return RunnableLambda(self._response_output)
        raise ValueError(f"Unsupported demo output schema: {schema}")

    def _sql_output(self, messages: list[BaseMessage]) -> SQLGeneratorOutput:
        self.last_sql_messages = messages
        self.sql_calls += 1
        return SQLGeneratorOutput(
            thinking="Apply the delivered order scope and aggregate amounts.",
            sql_query=self.sql,
            explanation="Scripted SQL generation; query execution remains real.",
            visualization_requested=False,
        )

    def _response_output(self, messages: list[BaseMessage]) -> ResponseGeneratorOutput:
        del messages
        self.response_calls += 1
        return ResponseGeneratorOutput(
            response="SQL 查询已执行，业务入口将根据查询结果回答。"
        )
