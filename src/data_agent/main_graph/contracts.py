"""State, tool inputs and tool outcomes shared by the business flow."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


class ToolErrorCode(StrEnum):
    """Keep P1-A codes stable; add only the classifications used by this adapter."""

    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    INVALID_TOOL_ARGUMENTS = "INVALID_TOOL_ARGUMENTS"
    UNKNOWN_METRIC = "UNKNOWN_METRIC"
    NO_BUSINESS_DATA_SOURCE = "NO_BUSINESS_DATA_SOURCE"
    SQL_ERROR = "SQL_ERROR"
    SQL_PERMISSION_DENIED = "SQL_PERMISSION_DENIED"
    SQL_TRANSIENT_ERROR = "SQL_TRANSIENT_ERROR"
    NL2SQL_ERROR = "NL2SQL_ERROR"
    TOOL_EXECUTION_ERROR = "TOOL_EXECUTION_ERROR"
    SQL_RECURSION_LIMIT = "SQL_RECURSION_LIMIT"
    GRAPH_RECURSION_LIMIT = "GRAPH_RECURSION_LIMIT"
    TOOL_CALL_LIMIT = "TOOL_CALL_LIMIT"


TERMINAL_ERRORS = {
    ToolErrorCode.NO_BUSINESS_DATA_SOURCE,  # Do not regenerate unsupported answers.
    ToolErrorCode.SQL_PERMISSION_DENIED,
    ToolErrorCode.SQL_TRANSIENT_ERROR,  # Returned only when no further retry is allowed.
    ToolErrorCode.SQL_RECURSION_LIMIT,
    ToolErrorCode.GRAPH_RECURSION_LIMIT,
    ToolErrorCode.TOOL_CALL_LIMIT,
}


class ToolResult(BaseModel):
    """The same JSON envelope is used for successful and failed tool calls."""

    ok: bool
    data: dict[str, Any] | None = None
    error_code: ToolErrorCode | None = None
    error: str | None = None
    attempts: int = Field(default=1, ge=0, le=2)

    @model_validator(mode="after")
    def _consistent_result(self) -> Self:
        if self.ok and (self.error_code is not None or self.error is not None):
            raise ValueError("A successful result cannot contain an error")
        if not self.ok and (self.error_code is None or not self.error):
            raise ValueError("A failed result needs an error code and message")
        return self

    @computed_field
    @property
    def outcome(self) -> Literal["success", "business_failure", "execution_error"]:
        if self.ok:
            return "success"
        business_errors = {
            ToolErrorCode.UNKNOWN_TOOL,
            ToolErrorCode.INVALID_TOOL_ARGUMENTS,
            ToolErrorCode.UNKNOWN_METRIC,
            ToolErrorCode.NO_BUSINESS_DATA_SOURCE,
            ToolErrorCode.SQL_ERROR,
            ToolErrorCode.SQL_PERMISSION_DENIED,
        }
        return (
            "business_failure"
            if self.error_code in business_errors
            else "execution_error"
        )


class MetricInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    metric: str = Field(
        min_length=1, max_length=64, description="Metric name, e.g. delivered_sales"
    )


class SalesQueryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(
        min_length=1,
        max_length=2000,
        description="Question with the exact metric scope",
    )
