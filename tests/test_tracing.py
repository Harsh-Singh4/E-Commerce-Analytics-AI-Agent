import json
import os
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from langsmith import Client

from agent.planning import QueryPlan, openai_planner
from agent.tracing import run_agent
from agent.workflow import DEFAULT_AS_OF, build_graph
from mcp_server.query_runner import QueryExecutionError, QueryResult


class TracingTests(unittest.IsolatedAsyncioTestCase):
    async def test_trace_links_workflow_stages_and_filters_payloads(self):
        decision = QueryPlan(
            action="query",
            sql="SELECT order_id FROM analytics.paid_orders /* private-sql */",
            date_start=date(2025, 6, 1),
            date_end_exclusive=DEFAULT_AS_OF,
            message=None,
        )
        model = Mock()
        model.with_structured_output.return_value.ainvoke = AsyncMock(return_value={
            "parsed": decision,
            "raw": SimpleNamespace(usage_metadata={
                "input_tokens": 19, "output_tokens": 8, "total_tokens": 27, "private": "private-model",
            }),
        })
        query = AsyncMock(side_effect=[
            QueryExecutionError("query_failed", "private-database-error"),
            QueryResult(["region"], [["private-row"]], 12.8, False),
        ])
        publisher = Mock(spec=Client)
        run_id = uuid4()
        with (
            patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": "test-langsmith",
                                    "OPENAI_API_KEY": "test-openai"}),
            patch("agent.planning.ChatOpenAI", return_value=model),
            patch("agent.tracing._client", return_value=publisher),
        ):
            result = await run_agent(
                build_graph(openai_planner(), query),
                "AOV in June private-question",
                DEFAULT_AS_OF,
                run_id=run_id,
                entrypoint="benchmark",
                metadata={"case_id": "D01", "context": "rag"},
            )
        self.assertEqual((result["status"], result["attempts"]), ("answered", 2))
        runs = [call.kwargs for call in publisher.create_run.call_args_list]
        root = runs[0]
        self.assertEqual(root["id"], run_id)
        self.assertEqual(root["extra"]["metadata"]["case_id"], "D01")
        self.assertEqual(root["outputs"]["document_ids"], ["kpi.average_order_value", "view.paid_orders"])
        self.assertEqual(root["outputs"]["row_count"], 1)

        mcp_runs = [run for run in runs if run["name"] == "mcp.query_analytics"]
        self.assertEqual([run["inputs"]["attempt"] for run in mcp_runs], [1, 2])
        self.assertEqual(mcp_runs[0]["error"], "query_failed")
        self.assertEqual(mcp_runs[1]["outputs"]["database_elapsed_ms"], 12.8)
        self.assertTrue(all(run["parent_run_id"] == run_id for run in mcp_runs))

        plan_ids = {run["id"] for run in runs if run["name"] == "plan"}
        models = [run for run in runs if run["name"] == "model.generate_plan"]
        self.assertEqual({run["parent_run_id"] for run in models}, plan_ids)
        self.assertEqual(models[0]["outputs"]["usage_metadata"], {
            "input_tokens": 19, "output_tokens": 8, "total_tokens": 27,
        })
        serialized = json.dumps(runs, default=str)
        self.assertNotIn("private-", serialized)
        self.assertNotIn("test-langsmith", serialized)
        self.assertNotIn("test-openai", serialized)

    async def test_missing_key_keeps_publishing_off(self):
        graph = Mock()
        graph.ainvoke = AsyncMock(return_value={"status": "answered"})
        with (
            patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": ""}),
            patch("agent.tracing._client") as client,
        ):
            result = await run_agent(graph, "AOV", DEFAULT_AS_OF, run_id=uuid4(), entrypoint="api")
        self.assertEqual(result["status"], "answered")
        client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
