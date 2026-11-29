import asyncio
import unittest
from collections import Counter
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from eval.reference import load_cases
from eval.run_benchmark import rows_match, run_suite, score_case, summarize


class BenchmarkTests(unittest.TestCase):
    def test_splits_have_distinct_cases_and_expected_sizes(self):
        development = load_cases("development")
        heldout = load_cases("heldout")
        self.assertEqual(len(development), 12)
        self.assertEqual(
            Counter(case.expected for case in heldout),
            {"answered": 30, "clarification": 5, "unsupported": 5},
        )
        self.assertTrue({case.question for case in development}.isdisjoint(case.question for case in heldout))

    def test_comparison_preserves_order_only_when_requested_and_keeps_duplicates(self):
        expected = [["Home", Decimal("2.50")], ["Home", Decimal("2.50")], ["Outdoors", Decimal("1.25")]]
        reordered = [["Outdoors", "1.25"], ["Home", "2.5"], ["Home", 2.5]]
        schema = ("text", "decimal")
        self.assertTrue(rows_match(expected, reordered, schema, ordered=False))
        self.assertFalse(rows_match(expected, reordered, schema, ordered=True))
        self.assertFalse(rows_match(expected, reordered[:2], schema, ordered=False))

    def test_numeric_scaling_does_not_equate_null_or_text(self):
        self.assertTrue(rows_match([[Decimal("605.73")]], [["605.729"]], ("decimal",), ordered=False))
        self.assertFalse(rows_match([[None]], [[0]], ("decimal",), ordered=False))
        self.assertFalse(rows_match([["001"]], [["1"]], ("text",), ordered=False))
        self.assertFalse(rows_match([[1]], [[1.5]], ("integer",), ordered=False))

    def test_date_and_classification_scores_are_independent(self):
        development = {case.id: case for case in load_cases("development")}
        answered = {
            "status": "answered",
            "answer": "June average order value is $605.73.",
            "retrieved_doc_ids": ["kpi.average_order_value"],
            "sources": [],
            "sql": "SELECT ...",
            "date_start": "2025-05-01",
            "date_end_exclusive": "2025-07-01",
            "columns": ["average_order_value"],
            "rows": [["605.73"]],
            "elapsed_ms": 20.0,
            "truncated": False,
            "attempts": 1,
            "error_code": None,
        }
        scored = score_case(development["D01"], [[Decimal("605.73")]], answered, 123.0)
        self.assertTrue(scored["result_matches"])
        self.assertFalse(scored["date_window_matches"])
        self.assertFalse(scored["passed"])

        clarification = {**answered, "status": "clarification", "answer": "Which period should I use?", "sql": None}
        self.assertFalse(score_case(development["D09"], None, clarification, 90.0)["passed"])
        clarification["attempts"] = 0
        clarify_score = score_case(development["D09"], None, clarification, 90.0)
        report = summarize([scored, clarify_score])
        self.assertEqual(report["sql_result_accuracy"]["accuracy_pct"], 100.0)
        self.assertEqual(report["answerable_with_correct_dates"]["accuracy_pct"], 0.0)
        self.assertEqual(report["clarification_accuracy"]["accuracy_pct"], 100.0)
        self.assertEqual(report["latency_ms"], {"p50": 106.5, "p95": 123.0})

    def test_rate_limit_exports_partial_results_and_stops(self):
        cases = load_cases("heldout")[:2]
        blocked = {
            "status": "error",
            "answer": "Provider quota reached.",
            "retrieved_doc_ids": [],
            "sql": None,
            "date_start": None,
            "date_end_exclusive": None,
            "columns": [],
            "rows": [],
            "truncated": False,
            "attempts": 0,
            "error_code": "model_rate_limited",
        }
        with patch("eval.run_benchmark.run_agent", new=AsyncMock(return_value=blocked)) as invoke:
            result = asyncio.run(run_suite(None, cases, {"H01": [[217]]}, context="rag"))
        self.assertEqual(result["stopped_reason"], "model_rate_limited")
        self.assertEqual((result["attempted_cases"], result["requested_cases"]), (1, 2))
        invoke.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
