"""Only the state of the business tool-calling graph."""

from typing import Annotated, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph import add_messages


class MainState(TypedDict):
    """messages holds the full model/tool conversation; other fields summarize it."""

    question: str
    messages: Annotated[list[AnyMessage], add_messages]
    tool_call_count: int
    final_response: str
    error: str | None
    tool_errors: NotRequired[dict[str, str]]
