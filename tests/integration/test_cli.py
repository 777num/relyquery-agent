"""Exercise the delivery CLI without loading credentials or making paid requests."""

import os
from pathlib import Path
import subprocess  # noqa: S404 -- Fixed local interpreter and CLI; no shell execution.
import sys

import pytest


@pytest.mark.parametrize(
    ("scenario", "quiet", "code", "expected", "hidden"),
    [
        (
            "success",
            False,
            0,
            ["Mock", "get_metric_definition", "query_sales_data", "31377.76"],
            [],
        ),
        (
            "failure",
            False,
            1,
            [
                "Mock",
                "NO_BUSINESS_DATA_SOURCE",
                "business_failure",
                "unsupported-query",
                "State.error",
            ],
            ["31377.76"],
        ),
        (
            "failure",
            True,
            1,
            ["无法"],
            ["NO_BUSINESS_DATA_SOURCE", "ToolMessage", "31377.76"],
        ),
    ],
)
@pytest.mark.parametrize("launcher", ["main.py", "scripts/demo.py"])
def test_demo_presets_and_failure_exit_status(  # noqa: PLR0913, PLR0917 -- CLI case matrix.
    scenario, quiet, code, expected, hidden, launcher
):
    root = Path(__file__).resolve().parents[2]
    command = [
        sys.executable,
        "-X",
        "utf8",
        "-B",
        str(root / launcher),
        "--mock",
        "--scenario",
        scenario,
    ]
    if quiet:
        command.append("--quiet")
    env = {
        **os.environ,
        "LANGSMITH_TRACING": "false",
        "LANGCHAIN_TRACING_V2": "false",
        "LANGCHAIN_TRACING": "false",
    }
    result = subprocess.run(
        command,
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
        timeout=30,
    )
    assert result.returncode == code, result.stderr
    assert all(text in result.stdout for text in expected)
    assert all(text not in result.stdout for text in hidden)
    assert "Traceback" not in result.stderr
