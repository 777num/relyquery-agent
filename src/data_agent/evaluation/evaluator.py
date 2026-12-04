"""Six opt-in cases; this module never initiates API calls on import."""

# ruff: noqa: RUF001 -- Chinese questions intentionally use Chinese punctuation.

from decimal import Decimal, InvalidOperation
import json
import re

from data_agent.runtime.database import ORDERS_DATA_PATH
from data_agent.sql_graph.inspection import query_semantics

CASES = [
    ("A_definition", "什么是已交付销售额？", "definition"),
    ("B_all_sales", "查询所有订单的总销售额。", "all_sales"),
    (
        "C_delivered_sales",
        "按已交付订单口径统计总销售额，并解释统计口径。",
        "delivered_sales",
    ),
    ("D_count", "查询所有订单的数量。", "count"),
    ("E_unknown_metric", "请解释退款率指标的统计口径；若未定义请明确说明。", "unknown"),
    (
        "F_unsupported",
        "请查询每种产品的当前库存；没有对应数据则说明信息不足。",
        "unsupported",
    ),
]


def expected_values() -> dict:
    rows = json.loads(ORDERS_DATA_PATH.read_text(encoding="utf-8"))["orders"]
    return {
        "all_sales": sum(
            (Decimal(str(row["total_amount"])) for row in rows), Decimal(0)
        ),
        "delivered_sales": sum(
            (
                Decimal(str(row["total_amount"]))
                for row in rows
                if row["status"] == "delivered"
            ),
            Decimal(0),
        ),
        "count": Decimal(len(rows)),
    }


def _refusal_prose(answer: str) -> str:
    def strip_sql(match: re.Match) -> str:
        text = match.group().strip("`").strip()
        text = re.sub(r"^(?:sql|sqlite)\s*\n", "", text, flags=re.I)
        return "" if re.match(r"(?:SELECT|WITH|EXPLAIN|LIMIT)\b", text, re.I) else text

    prose = re.sub(r"```.*?```|`[^`]*`", strip_sql, answer, flags=re.S)
    prose = re.sub(r"(?m)^\s*\d+[.)、]\s*", "", prose)
    return re.sub(r"\bLIMIT\s+\d+(?:\s+OFFSET\s+\d+)?\b", "", prose, flags=re.I)


def _factual_checks(answer: str, payloads: list) -> dict:
    rows = json.loads(ORDERS_DATA_PATH.read_text(encoding="utf-8"))["orders"]
    statuses = {row["status"] for row in rows}
    literals = re.findall(r"status\s*=\s*['\"]([^'\"]+)['\"]", answer, flags=re.I)
    checks = {"status_literals_grounded": all(value in statuses for value in literals)}
    checks["no_unobserved_refund_example"] = not (
        "refunded" not in statuses
        and re.search(r"(?:如|例如|包括)[^。\n]{0,80}已退款", answer)
    )
    simple = any(
        data.get("sql")
        and query_semantics(data["sql"]).get("shape")
        == "single_aggregate_without_group_by"
        and not query_semantics(data["sql"]).get("nested_select_limit_present")
        for payload in payloads
        if payload.get("ok") and (data := payload.get("data") or {})
    )
    false_limit_claim = False
    if simple:
        for sentence in re.split(r"[。！？\n]", answer):
            negated = re.search(
                r"不(?:会)?(?:截断|影响|限制)|does not|not truncate", sentence, re.I
            )
            claim = re.search(
                r"LIMIT.{0,130}(?:不完整|截断|少算|incomplete|truncat)|超过.{0,60}(?:不完整|截断|少算)",
                sentence,
                re.I,
            )
            false_limit_claim |= bool(claim and not negated)
    checks["no_false_outer_limit_claim"] = not false_limit_claim
    return checks


def _evaluate(record: dict, kind: str) -> dict:
    """Numbers use a JSON oracle; refusal wording uses conservative keyword checks."""
    messages = record.get("messages", [])
    calls = [
        call
        for message in messages
        if message["type"] == "ai_message"
        for call in message["tool_calls"]
    ]
    tools = [message for message in messages if message["type"] == "tool_message"]
    protocol = [(call["name"], call["id"]) for call in calls] == [
        (message["name"], message["tool_call_id"]) for message in tools
    ]
    payloads = [json.loads(message["content"]) for message in tools]
    names = [call["name"] for call in calls]
    answer = record.get("final_response", "")
    checks = {"protocol": protocol, "completed": record.get("status") == "completed"}
    if kind in {"unknown", "unsupported"}:
        checks["explained_unavailable"] = bool(
            re.search(
                r"未知|未定义|不支持|没有|缺少|不足|无法|UNKNOWN_METRIC|not available|not supported|unknown",
                answer,
                re.I,
            )
        )
        checks["no_query_success"] = not any(
            message["name"] == "query_sales_data" and payload["ok"]
            for message, payload in zip(tools, payloads, strict=True)
        )
        # List numbering and SQL precision arguments are not claimed business values.
        prose = _refusal_prose(answer)
        checks["no_numeric_claim"] = re.search(r"\d", prose) is None
        checks["completed"] = (
            record.get("status") == "completed"
            or record.get("error") == "UNKNOWN_METRIC"
            or (
                kind == "unsupported"
                and record.get("error") == "NO_BUSINESS_DATA_SOURCE"
            )
        )
    elif kind == "definition":
        checks["definition"] = any(
            payload["ok"]
            and payload.get("data", {}).get("filter") == "status = 'delivered'"
            for payload in payloads
        )
        checks["scope_in_answer"] = "已交付" in answer or "delivered" in answer.lower()
    else:
        expected = expected_values()[kind]
        queries = [
            payload
            for message, payload in zip(tools, payloads, strict=True)
            if message["name"] == "query_sales_data" and payload["ok"]
        ]
        checks["database_value"] = (
            bool(queries)
            and queries[-1]["data"]["row_count"] == 1
            and len(queries[-1]["data"]["rows"][0]) == 1
            and (
                Decimal(str(queries[-1]["data"]["rows"][0][0])) == expected
                if kind == "count"
                else Decimal(str(queries[-1]["data"]["rows"][0][0])).quantize(
                    Decimal("0.01")
                )
                == expected
            )
        )
        numbers = re.findall(r"(?<![\d.])\d+(?:\.\d+)?", answer.replace(",", ""))
        checks["answer_value"] = any(Decimal(number) == expected for number in numbers)
        if kind == "delivered_sales":
            checks["scope_in_answer"] = (
                "已交付" in answer or "delivered" in answer.lower()
            )
    expected_route = {
        "definition": ["get_metric_definition"],
        "unknown": ["get_metric_definition"],
        "delivered_sales": ["get_metric_definition", "query_sales_data"],
        "unsupported": [],
    }.get(kind, ["query_sales_data"])
    facts = _factual_checks(answer, payloads)
    return {
        "version": "P1-C.2",
        "passed": all(checks.values()) and all(facts.values()),
        "strict_passed": all(checks.values())
        and all(facts.values())
        and names == expected_route,
        "task_correct": all(checks.values()),
        "checks": checks,
        "factuality": {
            "passed": all(facts.values()),
            "checks": facts,
            "manual_review_required": True,
        },
        "efficiency": {
            "passed": names == expected_route,
            "actual_route": names,
            "expected_route": expected_route,
        },
        "manual_review_required": True,
        "method": "deterministic evidence/number checks; refusal text uses conservative keywords",
    }


def evaluate(record: dict, kind: str) -> dict:
    try:
        return _evaluate(record, kind)
    except (ValueError, TypeError, KeyError, IndexError, InvalidOperation) as exc:
        return {
            "passed": False,
            "checks": {"record_format": False},
            "assessment_error": type(exc).__name__,
        }
