import unittest
from datetime import date
from unittest.mock import AsyncMock

from agent.planning import QueryPlan
from agent.workflow import DEFAULT_AS_OF, build_graph
from mcp_server.query_runner import QueryExecutionError, QueryResult


QUESTION = {"question": "What was average basket value in June 2025?", "as_of": DEFAULT_AS_OF}
QUERY = "SELECT ROUND(AVG(order_total), 2) AS average_order_value FROM analytics.paid_orders"


def query_plan(sql=QUERY):
    return QueryPlan(
        action="query",
        sql=sql,
        date_start=date(2025, 6, 1),
        date_end_exclusive=DEFAULT_AS_OF,
        message=None,
    )


class AgentWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_answer_uses_tool_values_and_source_ids(self):
        planner = AsyncMock(return_value=query_plan())
        tool = AsyncMock(return_value=QueryResult(["average_order_value"], [["605.73"]], 21.5, False))
        result = await build_graph(planner, tool).ainvoke(QUESTION)
        self.assertEqual(result["status"], "answered")
        self.assertIn("$605.73", result["answer"])
        self.assertIn("2025-06-30 UTC", result["answer"])
        self.assertEqual(
            result["retrieved_doc_ids"],
            ["view.paid_order_lines", "view.paid_orders", "kpi.average_order_value"],
        )
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["sql"], QUERY)
        tool.assert_awaited_once_with(QUERY)
        self.assertEqual(planner.call_args.args[0].as_of, DEFAULT_AS_OF)

    async def test_query_can_use_schema_when_no_glossary_keyword_matches(self):
        planner = AsyncMock(return_value=query_plan())
        tool = AsyncMock(return_value=QueryResult(["average_order_value"], [["605.73"]], 21.5, False))
        request = {**QUESTION, "question": "What did a typical customer pay per transaction in June 2025?"}
        result = await build_graph(planner, tool).ainvoke(request)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["retrieved_doc_ids"], ["view.paid_order_lines", "view.paid_orders"])
        tool.assert_awaited_once_with(QUERY)

    async def test_clarification_and_unsupported_skip_the_database(self):
        for action, question, message in (
            ("clarification", "How are we doing?", "Which metric and period should I use?"),
            ("unsupported", "What is checkout conversion?", "Checkout events are unavailable."),
        ):
            with self.subTest(action=action):
                planner = AsyncMock(return_value=QueryPlan(
                    action=action, sql=None, date_start=None, date_end_exclusive=None, message=message
                ))
                tool = AsyncMock()
                result = await build_graph(planner, tool).ainvoke({"question": question, "as_of": DEFAULT_AS_OF})
                self.assertEqual(result["status"], action)
                self.assertEqual(result["answer"], message)
                self.assertEqual(result["attempts"], 0)
                tool.assert_not_awaited()

    async def test_query_failure_gets_one_repair_attempt(self):
        failure = QueryExecutionError("query_failed", "The database could not run this query.")
        planner = AsyncMock(side_effect=[query_plan("SELECT bad_column FROM analytics.paid_orders"), query_plan()])
        tool = AsyncMock(side_effect=[failure, failure])
        result = await build_graph(planner, tool).ainvoke(QUESTION)
        self.assertEqual((result["status"], result["error_code"], result["attempts"]), ("error", "query_failed", 2))
        self.assertEqual(planner.await_count, 2)
        self.assertEqual(tool.await_count, 2)
        repair = planner.call_args.args[0]
        self.assertIn("bad_column", repair.previous_sql)
        self.assertEqual(repair.feedback, str(failure))

    async def test_policy_rejection_does_not_retry(self):
        planner = AsyncMock(return_value=query_plan())
        tool = AsyncMock(side_effect=QueryExecutionError("rejected", "Use an approved view."))
        result = await build_graph(planner, tool).ainvoke(QUESTION)
        self.assertEqual((result["status"], result["error_code"], result["attempts"]), ("error", "rejected", 1))
        planner.assert_awaited_once()
        tool.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
