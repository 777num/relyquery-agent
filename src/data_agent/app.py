"""Application entry: python main.py --mock --scenario success"""

# ruff: noqa: RUF001 -- Chinese demo text and teaching comments.

import argparse
import asyncio
import logging
import os
import sys

from langchain_core.messages import AIMessage, ToolMessage

from data_agent.main_graph import MainAgentGraph
from data_agent.runtime.database import sales_database
from data_agent.runtime.mock_models import create_demo_models
from data_agent.runtime.models import (
    LiveSettings,
    ModelConfigurationError,
    run_experiment,
)
from data_agent.runtime.presentation import display_record

QUESTION = "按已交付订单口径统计总销售额，并解释口径。"
FAILURE_QUESTION = "查询当前产品库存。"


def main() -> None:
    """Read the application from here: inputs, dependencies, execution, output."""
    args = _parse_arguments()
    _configure_output(quiet=args.quiet)
    question = args.question or (
        FAILURE_QUESTION if args.scenario == "failure" else QUESTION
    )
    if args.mock:
        asyncio.run(run_demo(question, quiet=args.quiet, scenario=args.scenario))
        return
    try:
        settings = LiveSettings.from_env(args.provider)
    except ModelConfigurationError as exc:
        sys.stderr.write(f"Real model not run. {exc}\n")
        raise SystemExit(2) from exc
    record = asyncio.run(run_experiment(question, settings))
    display_record(record, quiet=args.quiet)
    if record["status"] != "completed":
        raise SystemExit(1)


async def run_demo(
    question: str = QUESTION, *, quiet: bool = False, scenario: str = "success"
) -> None:
    planner, sql_model = create_demo_models(question, scenario)
    with sales_database() as db:
        agent = MainAgentGraph(planner, sql_model, db)
        state = await agent.run(question)
    messages = []
    for message in state["messages"]:
        if isinstance(message, AIMessage):
            messages.append({"type": "ai_message", "tool_calls": message.tool_calls})
        elif isinstance(message, ToolMessage):
            messages.append({
                "type": "tool_message",
                "name": message.name,
                "tool_call_id": message.tool_call_id,
                "content": message.content,
            })
    display_record(
        {
            **state,
            "messages": messages,
            "mode": f"离线 Mock LLM / {scenario} 预设；真实工具、NL2SQL 子图和 SQLite 执行",
        },
        quiet=quiet,
    )
    if state["error"]:
        raise SystemExit(1)


# CLI parsing and console setup are below the request flow.


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Local RelyQuery Agent demo")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true", help="Use offline models")
    mode.add_argument("--real", action="store_true", help="Makes paid API calls")
    parser.add_argument(
        "--provider",
        choices=["openai", "azure_openai", "deepseek"],
        default="azure_openai",
    )
    parser.add_argument(
        "--scenario",
        choices=["success", "failure"],
        default="success",
        help="Preset question; in Mock mode also selects a fixed model script",
    )
    parser.add_argument(
        "--question", help="Override the question; Mock remains scripted"
    )
    parser.add_argument("--quiet", action="store_true", help="Show final answer only")
    return parser.parse_args()


def _configure_output(*, quiet: bool) -> None:
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        os.environ[name] = "false"
    logging.basicConfig(level=logging.ERROR)
    if quiet:
        logging.disable(logging.CRITICAL)
    for name in ("openai", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
