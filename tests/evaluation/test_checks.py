"""P1-C.1 regressions from observed model answers; no paid requests."""

import ast
import json

import pytest

from data_agent.evaluation.evaluator import evaluate, expected_values
from data_agent.main_graph.tools import create_sales_tools, get_metric_definition
from data_agent.runtime.database import ORDERS_DATA_PATH, sales_database
from data_agent.runtime.mock_models import OfflineDemoModel
from data_agent.sql_graph.inspection import query_semantics


def query_record(
    answer,
    sql="SELECT SUM(total_amount) FROM orders LIMIT 10000",
    *,
    with_definition=False,
):
    messages = []
    if with_definition:
        messages += [
            {
                "type": "ai_message",
                "tool_calls": [{"name": "get_metric_definition", "id": "metric"}],
            },
            {
                "type": "tool_message",
                "name": "get_metric_definition",
                "tool_call_id": "metric",
                "content": get_metric_definition("delivered_sales"),
            },
        ]
    messages += [
        {
            "type": "ai_message",
            "tool_calls": [{"name": "query_sales_data", "id": "query"}],
        },
        {
            "type": "tool_message",
            "name": "query_sales_data",
            "tool_call_id": "query",
            "content": json.dumps({
                "ok": True,
                "data": {
                    "sql": sql,
                    "rows": [[float(expected_values()["all_sales"])]],
                    "row_count": 1,
                },
            }),
        },
    ]
    return {"status": "completed", "messages": messages, "final_response": answer}


def test_correct_total_and_extra_lookup_are_separate_dimensions():
    record = query_record(str(expected_values()["all_sales"]), with_definition=True)
    assessed = evaluate(record, "all_sales")
    assert assessed["task_correct"] and assessed["passed"]
    assert not assessed["efficiency"]["passed"]
    record["final_response"] = "wrong total 123"
    assert not evaluate(record, "all_sales")["task_correct"]


def test_outer_limit_does_not_truncate_sum_but_input_limit_can():
    outer = "SELECT SUM(total_amount) FROM orders LIMIT 1"
    inner = "SELECT SUM(total_amount) FROM (SELECT total_amount FROM orders ORDER BY order_id LIMIT 1) LIMIT 1"
    with sales_database() as db:
        full = ast.literal_eval(db.run("SELECT SUM(total_amount) FROM orders"))[0][0]
        assert ast.literal_eval(db.run(outer))[0][0] == full
        assert ast.literal_eval(db.run(inner))[0][0] != full
    assert query_semantics(outer)["shape"] == "single_aggregate_without_group_by"
    assert not query_semantics(outer)["nested_select_limit_present"]
    assert query_semantics(inner)["nested_select_limit_present"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT status, SUM(total_amount) FROM orders GROUP BY status LIMIT 1",
        "SELECT SUM(total_amount) OVER () FROM orders LIMIT 1",
        "SELECT total_amount FROM orders LIMIT 1",
    ],
)
def test_other_sql_shapes_are_not_called_single_global_aggregate(sql):
    assert query_semantics(sql)["shape"] == "other_select"


def test_limit_explanation_facts_are_checked_without_rejecting_negation():
    record = query_record(
        str(expected_values()["all_sales"])
        + " LIMIT 10000 would truncate the input and make the sum incomplete."
    )
    assert not evaluate(record, "all_sales")["factuality"]["passed"]
    record["final_response"] = (
        str(expected_values()["all_sales"]) + " LIMIT does not truncate SUM input rows."
    )
    assert evaluate(record, "all_sales")["factuality"]["passed"]
    record["final_response"] = (
        str(expected_values()["all_sales"]) + " status = 'refunded'"
    )
    assert not evaluate(record, "all_sales")["factuality"]["passed"]


@pytest.mark.parametrize(
    "answer,expected",
    [
        (
            "Data not available.\n1. Only orders exists.\n2. SQL `LIMIT 10000` is not a stock quantity.",
            True,
        ),
        ("Data not available. Inventory is `123`.", False),
        ('Data not available. ```json\n{"inventory":123}\n```', False),
    ],
)
def test_refusal_formatting_does_not_hide_real_business_numbers(answer, expected):
    record = {"status": "completed", "messages": [], "final_response": answer}
    assert evaluate(record, "unsupported")["passed"] is expected


@pytest.mark.asyncio
async def test_metadata_comes_from_actual_database_not_status_examples():
    with sales_database() as db:
        tools = create_sales_tools(OfflineDemoModel(), db)
        definition = json.loads(tools[0].invoke({"metric": "delivered_sales"}))
        query = json.loads(await tools[1].ainvoke({"question": "delivered sales"}))
    statuses = sorted({
        row["status"]
        for row in json.loads(ORDERS_DATA_PATH.read_text(encoding="utf-8"))["orders"]
    })
    assert definition["data"]["business_context"]["observed_status_values"] == statuses
    assert query["data"]["business_context"]["observed_status_values"] == statuses
    assert (
        query["data"]["query_semantics"]["shape"] == "single_aggregate_without_group_by"
    )
