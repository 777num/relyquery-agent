"""Explicit paid evaluation, separate from pytest. Results go to ignored logs/."""

import argparse
import asyncio
from datetime import UTC, datetime
import json
import logging
import os
from pathlib import Path

from data_agent.evaluation.evaluator import CASES, evaluate
from data_agent.runtime.models import (
    LiveSettings,
    ModelConfigurationError,
    run_experiment,
)


async def evaluate_cases(settings, cases):
    records = []
    for case_id, question, kind in cases:
        record = await run_experiment(question, settings)
        record.update({
            "case_id": case_id,
            "kind": kind,
            "assessment": evaluate(record, kind),
        })
        records.append(record)
        print(
            f"{case_id}: status={record['status']} correct={record['assessment']['passed']} efficient={record['assessment'].get('efficiency', {}).get('passed')}"
        )
    return records


def main():
    parser = argparse.ArgumentParser(description="Opt-in real LLM evaluation (paid)")
    parser.add_argument("--real", action="store_true", required=True)
    parser.add_argument(
        "--provider",
        choices=["openai", "azure_openai", "deepseek"],
        default="azure_openai",
    )
    parser.add_argument("--basic", action="store_true", help="Only run A/B/C")
    parser.add_argument(
        "--output", type=Path, default=Path("logs/reliable_real_eval.json")
    )
    args = parser.parse_args()
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        os.environ[name] = "false"
    logging.basicConfig(level=logging.ERROR)
    cases = CASES[:3] if args.basic else CASES
    try:
        settings = LiveSettings.from_env(args.provider)
    except ModelConfigurationError as exc:
        records = [
            {
                "case_id": case_id,
                "question": question,
                "kind": kind,
                "status": "not_run",
                "reason": str(exc),
                "model_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "usd_cost": 0,
                "assessment": None,
            }
            for case_id, question, kind in cases
        ]
        print(f"Real model not run. {exc}")
    else:
        records = asyncio.run(evaluate_cases(settings, cases))
    report = {
        "created_at": datetime.now(UTC).isoformat(),
        "mode": "real",
        "records": records,
        "executed": sum(record["status"] != "not_run" for record in records),
        "monetary_cost_note": "No calls means zero cost; executed-call costs must be confirmed against provider billing.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Report: {args.output}")
    if not all(
        record.get("assessment") and record["assessment"]["passed"]
        for record in records
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
