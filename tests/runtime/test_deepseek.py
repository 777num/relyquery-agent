"""Offline protocol checks: real ChatOpenAI + in-memory HTTP transport, never DeepSeek."""

from functools import partial
import json
from pathlib import Path
import socket
import subprocess  # noqa: S404 - fixed local script paths, --help only, no shell
import sys

import httpx
from langchain_core.messages import HumanMessage
import pytest

from data_agent.main_graph.tools import DELIVERED_SALES_SQL
from data_agent.runtime.models import (
    DeepSeekChatOpenAI,
    LiveSettings,
    ModelConfigurationError,
    run_experiment,
)
from data_agent.sql_graph.outputs import ResponseGeneratorOutput, SQLGeneratorOutput


@pytest.fixture(autouse=True)
def offline_config(monkeypatch):
    # Synthetic dotenv mapping: never open the user's .env or read their key.
    monkeypatch.setattr(
        "data_agent.runtime.models.dotenv_values",
        lambda _path: {"DEEPSEEK_API_KEY": "offline-test-key"},
    )
    for name in (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_MODEL",
        "RELIABLE_PLANNER_MODEL",
        "RELIABLE_SQL_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        monkeypatch.setenv(name, "false")
    connect = socket.socket.connect

    def local_only(sock, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)
        raise AssertionError("Real API connections are forbidden")

    monkeypatch.setattr(socket.socket, "connect", local_only)


def test_deepseek_defaults_are_current_and_keys_hidden():
    settings = LiveSettings.from_env("deepseek")
    assert settings.endpoint == "https://api.deepseek.com"
    assert settings.planner_model == settings.sql_model == "deepseek-flash"
    assert settings.key not in repr(settings)


def test_deepseek_missing_key_is_reported_without_fallback(monkeypatch):
    monkeypatch.setattr("data_agent.runtime.models.dotenv_values", lambda _path: {})
    with pytest.raises(ModelConfigurationError, match="DEEPSEEK_API_KEY"):
        LiveSettings.from_env("deepseek")


def test_independent_models_and_env_precedence(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-flash")
    monkeypatch.setenv("RELIABLE_PLANNER_MODEL", "planner-override")
    monkeypatch.setenv("RELIABLE_SQL_MODEL", "sql-override")
    settings = LiveSettings.from_env("deepseek")
    assert (settings.planner_model, settings.sql_model) == (
        "planner-override",
        "sql-override",
    )


def completion(message, finish="tool_calls"):
    return httpx.Response(
        200,
        json={
            "id": "offline-response",
            "object": "chat.completion",
            "created": 0,
            "model": "deepseek-flash",
            "choices": [{"index": 0, "finish_reason": finish, "message": message}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    )


def tool_call(name, args, call_id):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }


def check_payload(request):
    assert request.url.host == "api.deepseek.com"
    assert request.url.path == "/chat/completions"
    body = json.loads(request.content)
    assert body["model"] == "deepseek-flash"
    assert body["thinking"] == {"type": "disabled"}
    assert body["max_tokens"] == 1200
    assert "max_completion_tokens" not in body
    assert "response_format" not in body
    assert "parallel_tool_calls" not in body
    assert all(not tool["function"].get("strict") for tool in body["tools"])
    return body


@pytest.mark.asyncio
@pytest.mark.parametrize("schema", [SQLGeneratorOutput, ResponseGeneratorOutput])
async def test_structured_outputs_use_function_calling_and_pydantic(
    monkeypatch, schema
):
    expected = (
        {
            "thinking": "offline",
            "sql_query": DELIVERED_SALES_SQL,
            "explanation": "offline",
            "visualization_requested": False,
        }
        if schema is SQLGeneratorOutput
        else {"response": "offline result", "confidence": 1}
    )

    def handle(request):
        body = check_payload(request)
        assert body["tool_choice"]["function"]["name"] == schema.__name__
        return completion(tool_call(schema.__name__, expected, "structured"))

    transport = httpx.MockTransport(handle)
    with httpx.Client(transport=transport) as sync_client:
        async with httpx.AsyncClient(transport=transport) as async_client:
            monkeypatch.setattr(
                "data_agent.runtime.models.DeepSeekChatOpenAI",
                partial(
                    DeepSeekChatOpenAI,
                    http_client=sync_client,
                    http_async_client=async_client,
                ),
            )
            _, model = LiveSettings.from_env("deepseek").create_models()
            assert model.request_timeout == 30 and model.max_retries == 0
            runnable = model.with_structured_output(schema)
            messages = [HumanMessage(content="offline protocol test")]
            result = (
                await runnable.ainvoke(messages)
                if schema is SQLGeneratorOutput
                else runnable.invoke(messages)
            )
            assert isinstance(result, schema) and result.model_dump() == expected
            with pytest.raises(ValueError, match="non-strict function_calling"):
                model.with_structured_output(schema, method="json_schema")


@pytest.mark.asyncio
async def test_native_tool_loop_with_real_sqlite_and_no_network(monkeypatch):
    bodies = []

    def handle(request):
        body = check_payload(request)
        bodies.append(body)
        name = body["tools"][0]["function"]["name"]
        if name == "SQLGeneratorOutput":
            return completion(
                tool_call(
                    name,
                    {
                        "thinking": "offline",
                        "sql_query": DELIVERED_SALES_SQL,
                        "explanation": "offline",
                        "visualization_requested": False,
                    },
                    "sql",
                )
            )
        if name == "ResponseGeneratorOutput":
            return completion(
                tool_call(name, {"response": "offline SQL completed"}, "response")
            )
        results = [message for message in body["messages"] if message["role"] == "tool"]
        if not results:
            return completion(
                tool_call(
                    "get_metric_definition", {"metric": "delivered_sales"}, "metric"
                )
            )
        assert results[0]["tool_call_id"] == "metric"
        if len(results) == 1:
            definition = json.loads(results[0]["content"])["data"]
            return completion(
                tool_call(
                    "query_sales_data",
                    {"question": "Sum orders with " + definition["filter"]},
                    "query",
                )
            )
        assert results[1]["tool_call_id"] == "query"
        value = json.loads(results[1]["content"])["data"]["rows"][0][0]
        return completion(
            {"role": "assistant", "content": f"delivered sales: {value}"}, "stop"
        )

    transport = httpx.MockTransport(handle)
    with httpx.Client(transport=transport) as sync_client:
        async with httpx.AsyncClient(transport=transport) as async_client:
            monkeypatch.setattr(
                "data_agent.runtime.models.DeepSeekChatOpenAI",
                partial(
                    DeepSeekChatOpenAI,
                    http_client=sync_client,
                    http_async_client=async_client,
                ),
            )
            report = await run_experiment(
                "Explain delivered sales", LiveSettings.from_env("deepseek")
            )
    assert report["status"] == "completed" and report["model_calls"] == 5
    assert "31377.76" in report["final_response"]
    assert len(bodies) == 5 and report["input_tokens"] == 50
    assert "offline-test-key" not in json.dumps(report)


@pytest.mark.parametrize("script", ["demo.py", "evaluate.py"])
def test_cli_accepts_deepseek_without_loading_credentials(script):
    path = Path(__file__).resolve().parents[2] / "scripts" / script
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(path), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "deepseek" in result.stdout
