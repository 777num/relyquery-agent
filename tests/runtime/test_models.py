"""Provider and evaluation tests are strictly offline; no real API calls."""

# ruff: noqa: RUF001 -- Chinese refusal examples use Chinese punctuation.

import json
from unittest.mock import Mock

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult, LLMResult
from langchain_core.runnables import RunnableLambda
import pytest

from data_agent.evaluation.evaluator import CASES, evaluate, expected_values
from data_agent.runtime.mock_models import OfflineDemoModel
from data_agent.runtime.models import (
    CallBudgetExceededError,
    ExperimentUsage,
    LiveSettings,
    ModelConfigurationError,
    redact,
    run_experiment,
)
from data_agent.sql_graph.outputs import SQLGeneratorOutput


class MeteredSQLDemo(OfflineDemoModel):
    """Exercise ChatModel callbacks inside structured output without making HTTP calls."""

    def _generate(self, _messages, **_kwargs):
        self.model_calls += 1
        return ChatResult(
            generations=[
                ChatGeneration(message=AIMessage(content="offline structured request"))
            ]
        )

    def with_structured_output(self, schema, **kwargs):
        parsed = super().with_structured_output(schema, **kwargs)

        def invoke(messages, config):
            self.invoke(messages, config=config)
            return parsed.invoke(messages, config=config)

        return RunnableLambda(invoke)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in (
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_DEPLOYMENT",
        "RELIABLE_PLANNER_MODEL",
        "RELIABLE_SQL_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("data_agent.runtime.models.dotenv_values", lambda _path: {})
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        monkeypatch.setenv(name, "false")


@pytest.mark.parametrize("provider", ["openai", "azure_openai"])
def test_missing_credentials_fail_before_model_creation(provider):
    with pytest.raises(ModelConfigurationError, match="Missing configuration"):
        LiveSettings.from_env(provider)


@pytest.mark.parametrize("provider", ["openai", "azure_openai"])
def test_chat_models_have_bounded_independent_configuration(monkeypatch, provider):
    azure = provider == "azure_openai"
    monkeypatch.setenv(
        "AZURE_OPENAI_API_KEY" if azure else "OPENAI_API_KEY", "offline-test-secret"
    )
    monkeypatch.setenv("RELIABLE_PLANNER_MODEL", "planner-deployment")
    monkeypatch.setenv("RELIABLE_SQL_MODEL", "sql-deployment")
    if azure:
        monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
        monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "default-deployment")
    constructor = Mock()
    monkeypatch.setattr(
        "data_agent.runtime.models.AzureChatOpenAI"
        if azure
        else "data_agent.runtime.models.ChatOpenAI",
        constructor,
    )
    settings = LiveSettings.from_env(provider)
    settings.create_models()
    calls = [call.kwargs for call in constructor.call_args_list]
    field = "azure_deployment" if azure else "model"
    assert [call[field] for call in calls] == ["planner-deployment", "sql-deployment"]
    assert all(
        call["timeout"] == 30
        and call["max_tokens"] == 1200
        and call["max_retries"] == 0
        for call in calls
    )
    assert settings.key not in repr(settings)


def test_real_chatmodel_interfaces_build_without_network():
    models = LiveSettings(
        "openai", "offline-test-key", "gpt-4.1-mini", "gpt-4.1-mini"
    ).create_models()
    model, sql = models
    bound = model.bind_tools([
        {
            "name": "metric",
            "description": "metric",
            "parameters": {"type": "object", "properties": {}},
        }
    ])
    structured = sql.with_structured_output(SQLGeneratorOutput)
    assert callable(bound.ainvoke) and callable(structured.ainvoke)


def test_request_budget_and_deadline_stop_before_next_call():
    budget = ExperimentUsage(max_calls=1)
    budget.on_chat_model_start({}, [])
    with pytest.raises(CallBudgetExceededError):
        budget.on_chat_model_start({}, [])
    assert budget.calls == 1
    expired = ExperimentUsage(deadline_seconds=-1)
    with pytest.raises(CallBudgetExceededError):
        expired.on_chat_model_start({}, [])
    assert expired.calls == 0


def test_usage_count_and_redaction():
    callback = ExperimentUsage()
    callback.on_llm_end(
        LLMResult(
            generations=[
                [
                    ChatGeneration(
                        message=AIMessage(
                            content="ok",
                            usage_metadata={
                                "input_tokens": 10,
                                "output_tokens": 2,
                                "total_tokens": 12,
                            },
                        )
                    )
                ]
            ]
        )
    )
    assert (callback.input_tokens, callback.output_tokens) == (10, 2)
    result = redact(
        {
            "api_key": "hidden",
            "text": "configured-secret Bearer token",
            "nested": ["configured-secret"],
        },
        ["configured-secret"],
    )
    assert "configured-secret" not in json.dumps(result) and "api_key" not in result
    assert "Bearer token" not in result["text"]


@pytest.mark.asyncio
async def test_callbacks_include_inner_calls_and_actual_tool_results():
    settings = LiveSettings("openai", "offline-test-key", "offline", "offline")
    record = await run_experiment(
        CASES[2][1], settings, models=(OfflineDemoModel(), MeteredSQLDemo())
    )
    assert record["status"] == "completed"
    assert record["model_calls"] == record["completed_calls"] == 5
    assert any(event["type"] == "tool_message" for event in record["events"])
    assert evaluate(record, "delivered_sales")["passed"]
    assert not record["usage_complete"] and record["usd_cost"] is None
    record["final_response"] = "wrong amount"
    assert not evaluate(record, "delivered_sales")["passed"]


@pytest.mark.asyncio
async def test_shared_budget_covers_sql_model_too():
    settings = LiveSettings(
        "openai", "offline-test-key", "offline", "offline", max_calls=2
    )
    record = await run_experiment(
        CASES[2][1], settings, models=(OfflineDemoModel(), MeteredSQLDemo())
    )
    assert record["model_calls"] == 2 and record["status"] == "error"
    assert "31377.76" not in record["final_response"]


def test_oracle_and_refusal_checks_are_not_fake_success():
    assert len(CASES) == 6
    assert str(expected_values()["all_sales"]) == "47915.95"
    refused = {
        "status": "completed",
        "messages": [],
        "final_response": "没有产品库存数据，无法查询。",
    }
    assert evaluate(refused, "unsupported")["passed"]
    refused["final_response"] = "库存是123。"
    assert not evaluate(refused, "unsupported")["passed"]
    assert not evaluate({"status": "not_run"}, "all_sales")["passed"]


def test_money_check_accepts_sqlite_float_precision_but_rejects_wrong_amount():
    record = {
        "status": "completed",
        "final_response": "47915.95",
        "messages": [
            {
                "type": "ai_message",
                "tool_calls": [{"name": "query_sales_data", "id": "one"}],
            },
            {
                "type": "tool_message",
                "name": "query_sales_data",
                "tool_call_id": "one",
                "content": json.dumps({
                    "ok": True,
                    "data": {"rows": [[47915.950000000004]], "row_count": 1},
                }),
            },
        ],
    }
    assert evaluate(record, "all_sales")["passed"]
    record["final_response"] = "47916"
    assert not evaluate(record, "all_sales")["passed"]
