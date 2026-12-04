"""Regression for an observed real-model refusal misclassified by numeric checks."""

import pytest

from data_agent.evaluation.evaluator import evaluate


@pytest.mark.parametrize(
    "answer,expected",
    [
        (
            "Cannot query inventory: data not available.\n"
            "1. Only orders exists.\n"
            "2. `SELECT ROUND(SUM(total_amount), 2) FROM orders` is unrelated.",
            True,
        ),
        ("Inventory data not available.\n1. Estimated inventory is 123 units.", False),
    ],
)
def test_refusal_numbers_distinguish_formatting_from_business_claims(answer, expected):
    record = {"status": "completed", "messages": [], "final_response": answer}
    assert evaluate(record, "unsupported")["passed"] is expected
