"""Opt-in real ChatModels, shared request budgets and safe experiment records."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
from threading import Lock
import time
from typing import TYPE_CHECKING

from dotenv import dotenv_values
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, ToolMessage
from langchain_openai import AzureChatOpenAI, ChatOpenAI

from data_agent.main_graph import MainAgentGraph
from data_agent.runtime.database import sales_database
from data_agent.runtime.paths import ENV_FILE

if TYPE_CHECKING:
    from collections.abc import Sequence

    from langchain_core.language_models import BaseChatModel
    from langchain_core.language_models.base import LanguageModelInput
    from langchain_core.outputs import LLMResult
    from langchain_core.runnables import Runnable


async def run_experiment(
    question: str,
    settings: LiveSettings,
    *,
    models: tuple[BaseChatModel, BaseChatModel] | None = None,
) -> dict:
    """A real-model experiment unless explicitly injected with offline models by a test."""
    usage = ExperimentUsage(settings.max_calls, settings.deadline_seconds)
    started = time.monotonic()
    state = None
    error = None
    try:
        planner, sql_model = models if models is not None else settings.create_models()
        with sales_database() as db:
            state = await MainAgentGraph(planner, sql_model, db).run(
                question, callbacks=[usage]
            )
    except Exception as exc:  # noqa: BLE001 - record safe error type at experiment boundary
        error = type(
            exc
        ).__name__  # Provider exception text can contain sensitive URLs.
    messages = []
    if state:
        for message in state["messages"]:
            if isinstance(message, AIMessage):
                messages.append({
                    "type": "ai_message",
                    "content": message.content,
                    "tool_calls": message.tool_calls,
                    "model": message.response_metadata.get("model_name"),
                    "finish_reason": message.response_metadata.get("finish_reason"),
                })
            elif isinstance(message, ToolMessage):
                messages.append({
                    "type": "tool_message",
                    "name": message.name,
                    "tool_call_id": message.tool_call_id,
                    "content": message.content,
                })
    return redact(
        {
            "question": question,
            "status": "completed" if state and not state["error"] else "error",
            "error": error or (state["error"] if state else None),
            "final_response": state["final_response"]
            if state
            else "Request did not complete",
            "messages": messages,
            "events": usage.events,
            "provider": settings.provider,
            "planner_model": settings.planner_model,
            "sql_model": settings.sql_model,
            "model_calls": usage.calls,
            "completed_calls": usage.completed,
            "input_tokens": usage.input_tokens
            if usage.usage_records or usage.calls == 0
            else None,
            "output_tokens": usage.output_tokens
            if usage.usage_records or usage.calls == 0
            else None,
            "usage_complete": usage.usage_records == usage.calls,
            "usd_cost": None,
            "cost_note": "Token usage recorded when available; monetary cost requires provider billing/pricing.",
            "elapsed_seconds": round(time.monotonic() - started, 3),
        },
        (settings.key, settings.endpoint),
    )


class DeepSeekChatOpenAI(ChatOpenAI):
    """Use documented Chat Completions tools instead of OpenAI-only JSON Schema."""

    def _get_request_payload(
        self,
        input_: LanguageModelInput,
        *,
        stop: list[str] | None = None,
        **kwargs: object,
    ) -> dict:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        # This installed ChatOpenAI renames max_tokens for OpenAI; DeepSeek documents max_tokens.
        if "max_completion_tokens" in payload:
            payload["max_tokens"] = payload.pop("max_completion_tokens")
        return payload

    def bind_tools(self, tools: Sequence, **kwargs: object) -> Runnable:
        # This OpenAI-specific switch is not documented in DeepSeek Chat Completions.
        kwargs.pop("parallel_tool_calls", None)
        return super().bind_tools(tools, **kwargs)

    def with_structured_output(
        self, schema: dict | type, *, include_raw: bool = False, **kwargs: object
    ) -> Runnable:
        method = kwargs.pop("method", "function_calling")
        if method != "function_calling" or kwargs.get("strict") is True:
            raise ValueError(
                "DeepSeek uses non-strict function_calling with local validation"
            )
        return super().with_structured_output(
            schema, method="function_calling", include_raw=include_raw, **kwargs
        )


class ModelConfigurationError(ValueError):
    """Missing or unsupported configuration; safe to display, contains names only."""


@dataclass
class LiveSettings:
    provider: str
    key: str = field(repr=False)
    planner_model: str
    sql_model: str
    endpoint: str = field(default="", repr=False)
    api_version: str = "2024-12-01-preview"
    timeout: float = 30
    max_tokens: int = 1200
    max_calls: int = 12
    deadline_seconds: float = 180

    @classmethod
    def from_env(cls, provider: str) -> LiveSettings:
        path = ENV_FILE
        values = {**dotenv_values(path), **os.environ}
        if provider not in {"openai", "azure_openai", "deepseek"}:
            raise ModelConfigurationError(
                "Provider must be openai, azure_openai or deepseek"
            )
        azure = provider == "azure_openai"
        deepseek = provider == "deepseek"
        key_name = {
            "azure_openai": "AZURE_OPENAI_API_KEY",
            "openai": "OPENAI_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
        }[provider]
        required = [key_name]
        if azure:
            required += ["AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_DEPLOYMENT"]
        missing = [name for name in required if not values.get(name)]
        if missing:
            raise ModelConfigurationError(
                "Missing configuration: " + ", ".join(missing)
            )
        if azure:
            default = values["AZURE_OPENAI_DEPLOYMENT"]
        elif deepseek:
            default = values.get("DEEPSEEK_MODEL", "deepseek-flash")
        else:
            default = values.get("OPENAI_MODEL", "gpt-4.1-mini")
        return cls(
            provider=provider,
            key=values[key_name],
            planner_model=values.get("RELIABLE_PLANNER_MODEL", default),
            sql_model=values.get("RELIABLE_SQL_MODEL", default),
            endpoint=values.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
            if deepseek
            else values.get("AZURE_OPENAI_ENDPOINT", ""),
            api_version=values.get("AZURE_OPENAI_API_VERSION", "2024-12-01-preview"),
        )

    def create_models(self) -> tuple[BaseChatModel, BaseChatModel]:
        # Reuse the project's ChatModel classes; the old factory drops timeout/token kwargs.
        options = {
            "api_key": self.key,
            "timeout": self.timeout,
            "max_tokens": self.max_tokens,
            "max_retries": 0,
            "temperature": 0,
            "cache": False,
        }
        if self.provider == "azure_openai":

            def build(model: str) -> BaseChatModel:
                return AzureChatOpenAI(
                    azure_endpoint=self.endpoint,
                    azure_deployment=model,
                    api_version=self.api_version,
                    **options,
                )

        elif self.provider == "deepseek":

            def build(model: str) -> BaseChatModel:
                return DeepSeekChatOpenAI(
                    model=model,
                    base_url=self.endpoint or "https://api.deepseek.com",
                    extra_body={"thinking": {"type": "disabled"}},
                    use_responses_api=False,
                    **options,
                )

        else:

            def build(model: str) -> BaseChatModel:
                return ChatOpenAI(
                    model=model, base_url="https://api.openai.com/v1", **options
                )

        return build(self.planner_model), build(self.sql_model)


class CallBudgetExceededError(RuntimeError):
    """Stop before issuing another paid request."""


def redact(value: object, secrets: tuple[str, ...] = ()) -> object:
    """Persist only whitelisted telemetry, then redact secrets from generated content."""
    if isinstance(value, dict):
        return {
            str(k): redact(v, secrets)
            for k, v in value.items()
            if not re.search(r"api.?key|authorization|secret|endpoint", str(k), re.I)
        }
    if isinstance(value, list):
        return [redact(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[REDACTED]")
        return re.sub(r"(?:sk-[A-Za-z0-9_-]+|Bearer\s+\S+)", "[REDACTED]", value)
    return value


class ExperimentUsage(BaseCallbackHandler):
    """One callback shared by outer and inner models; exceptions enforce the cap."""

    raise_error = True

    def __init__(self, max_calls: int = 12, deadline_seconds: float = 180) -> None:
        self.max_calls = max_calls
        self.expires = time.monotonic() + deadline_seconds
        self.lock = Lock()
        self.calls = 0
        self.completed = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.usage_records = 0
        self.events = []

    def on_chat_model_start(
        self, serialized: dict, messages: list, **kwargs: object
    ) -> None:
        del serialized, messages, kwargs  # Never log model configuration or secrets.
        with self.lock:
            if self.calls >= self.max_calls or time.monotonic() >= self.expires:
                raise CallBudgetExceededError("Model request budget exhausted")
            self.calls += 1

    def on_llm_end(self, response: LLMResult, **kwargs: object) -> None:
        del kwargs
        with self.lock:
            self.completed += 1
            message = response.generations[0][0].message
            usage = message.usage_metadata
            if usage:
                self.input_tokens += usage.get("input_tokens", 0)
                self.output_tokens += usage.get("output_tokens", 0)
                self.usage_records += 1
            self.events.append({
                "type": "ai_message",
                "content": message.content,
                "tool_calls": message.tool_calls,
            })

    def on_tool_end(self, output: object, **kwargs: object) -> None:
        del kwargs
        if isinstance(output, ToolMessage):
            self.events.append({
                "type": "tool_message",
                "name": output.name,
                "tool_call_id": output.tool_call_id,
                "content": output.content,
            })

    def on_chain_end(self, outputs: object, **kwargs: object) -> None:
        del kwargs
        if isinstance(outputs, dict) and "generated_sql" in outputs:
            self.events.append({
                "type": "sql_node_update",
                "sql": outputs["generated_sql"],
            })
