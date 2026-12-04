"""Bounded model/tool loop, independent of the original DataAgentFlow."""

# ruff: noqa: RUF001, RUF003 -- Chinese teaching notes use Chinese punctuation.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from langchain_core.messages import (
    AIMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import (
    RunnableConfig,  # noqa: TC002 - inspected by LangGraph
)
from pydantic import ValidationError

from data_agent.main_graph.contracts import TERMINAL_ERRORS, ToolErrorCode, ToolResult
from data_agent.main_graph.prompts import SYSTEM_PROMPT
from data_agent.main_graph.state import MainState  # noqa: TC001 -- Runtime node schema.

if TYPE_CHECKING:
    from langchain_core.messages.tool import ToolCall
    from langchain_core.runnables import Runnable
    from langchain_core.tools import StructuredTool

logger = logging.getLogger(__name__)


class MainNodes:
    """Main graph node handlers; graph assembly lives in graph.py."""

    def __init__(
        self,
        model: Runnable,
        tools_by_name: dict[str, StructuredTool],
        max_tool_calls: int,
    ) -> None:
        self._model = model
        self._tools_by_name = tools_by_name
        self.max_tool_calls = max_tool_calls

    async def call_model(self, state: MainState, config: RunnableConfig) -> dict:
        response = await self._model.ainvoke(
            [SystemMessage(content=SYSTEM_PROMPT), *state["messages"]], config=config
        )
        if not isinstance(response, AIMessage):
            raise TypeError("The planner must return an AIMessage")
        if not response.tool_calls and state.get("tool_errors"):
            # 失败未被同一工具的成功结果解决时，不采纳模型声称成功的最终文本。
            response = response.model_copy(
                update={"content": failure_response(state["tool_errors"])}
            )
        # 只返回新增消息；add_messages 会把它合并进 State，而不是覆盖历史。
        update = {"messages": [response]}
        if not response.tool_calls:
            update["final_response"] = (
                response.content
                if isinstance(response.content, str)
                else str(response.content)
            )
        return update

    async def call_tools(self, state: MainState, config: RunnableConfig) -> dict:
        count = state["tool_call_count"]
        messages = []
        errors = dict(state.get("tool_errors", {}))
        terminal_code = None
        for call in state["messages"][-1].tool_calls:
            # 按单个工具调用计数，同一 AIMessage 中的批量调用也不能越过上限。
            if terminal_code is not None:
                message = make_tool_error_message(
                    call,
                    terminal_code,
                    "An earlier tool returned a terminal failure; this call was not executed",
                )
            elif count >= self.max_tool_calls:
                message = make_tool_error_message(
                    call, ToolErrorCode.TOOL_CALL_LIMIT, "Tool call budget exhausted"
                )
            else:
                count += 1
                message = await self.execute_tool(call, config)
            messages.append(message)
            result = ToolResult.model_validate_json(message.content)
            log_tool_result(message, result)
            if result.ok:
                errors.pop(call["name"], None)
            else:
                errors[call["name"]] = result.error_code
                if result.error_code in TERMINAL_ERRORS:
                    terminal_code = result.error_code
        # 口径工具成功不能抹掉 SQL 工具尚未解决的失败。
        error = terminal_code or next(iter(errors.values()), None)
        update = {
            "messages": messages,
            "tool_call_count": count,
            "error": error,
            "tool_errors": errors,
        }
        if terminal_code is not None:
            update["final_response"] = failure_response(errors)
        return update

    async def execute_tool(self, call: ToolCall, config: RunnableConfig) -> ToolMessage:
        tool = self._tools_by_name.get(call["name"])
        if tool is None:
            return make_tool_error_message(
                call, ToolErrorCode.UNKNOWN_TOOL, "Requested tool is not registered"
            )
        try:
            # 传入完整 ToolCall，让 LangChain 自动把原调用 ID 放进 ToolMessage。
            message = await tool.ainvoke(call, config=config)
        except ValidationError as exc:
            return make_tool_error_message(
                call, ToolErrorCode.INVALID_TOOL_ARGUMENTS, str(exc)
            )
        except Exception as exc:  # noqa: BLE001 - one failed tool must not lose other call IDs
            return make_tool_error_message(
                call, ToolErrorCode.TOOL_EXECUTION_ERROR, str(exc), attempts=1
            )
        try:
            if not isinstance(message, ToolMessage):
                raise TypeError("Tool did not return a ToolMessage")
            if message.tool_call_id != call["id"] or message.name != call["name"]:
                raise ValueError("Tool result does not match the requested tool call")
            result = ToolResult.model_validate_json(message.content)
        except (ValidationError, TypeError, ValueError) as exc:
            return make_tool_error_message(
                call,
                ToolErrorCode.TOOL_EXECUTION_ERROR,
                f"Invalid tool result: {exc}",
                attempts=1,
            )
        if not result.ok:
            message.status = "error"
        return message


def make_tool_error_message(
    call: ToolCall, code: ToolErrorCode, message: str, *, attempts: int = 0
) -> ToolMessage:
    return ToolMessage(
        content=ToolResult(
            ok=False, error_code=code, error=message, attempts=attempts
        ).model_dump_json(),
        name=call["name"],
        tool_call_id=call["id"],
        status="error",
    )


def failure_response(errors: dict[str, str]) -> str:
    details = "; ".join(f"{name}: {code}" for name, code in errors.items())
    if ToolErrorCode.NO_BUSINESS_DATA_SOURCE in errors.values():
        return (
            f"无法从当前数据库取得所需业务数据：查询没有可验证的业务表来源。{details}。"
        )
    return f"请求未完成：{details}。"


def log_tool_result(message: ToolMessage, result: ToolResult) -> None:
    logger.log(
        logging.INFO if result.ok else logging.WARNING,
        "tool=%s tool_call_id=%s outcome=%s error_code=%s attempts=%d",
        message.name,
        message.tool_call_id,
        result.outcome,
        result.error_code,
        result.attempts,
    )
