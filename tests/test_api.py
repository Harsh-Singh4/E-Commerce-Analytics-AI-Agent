import os
import unittest
from datetime import date
from unittest.mock import AsyncMock, patch
from uuid import UUID

from fastapi.testclient import TestClient

from agent.planning import QueryPlan
from api.main import create_app


class ApiTests(unittest.TestCase):
    def test_ask_passes_the_question_and_date_to_the_graph(self):
        planner = AsyncMock(return_value=QueryPlan(
            action="clarification",
            sql=None,
            date_start=None,
            date_end_exclusive=None,
            message="Which reporting period should I use?",
        ))
        with TestClient(create_app(planner)) as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok", "planner_configured": True})
            response = client.post("/ask", json={"question": "  How are sales doing? ", "as_of": "2025-06-15"})

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["status"], "clarification")
        self.assertEqual(result["attempts"], 0)
        UUID(result["run_id"])
        self.assertEqual(result["retrieved_doc_ids"], [source["id"] for source in result["sources"]])
        request = planner.call_args.args[0]
        self.assertEqual(request.question, "How are sales doing?")
        self.assertEqual(request.as_of, date(2025, 6, 15))

    def test_api_reports_setup_state_and_validates_input(self):
        with (
            patch.dict(os.environ, {"ANALYTICS_PROVIDER": "openai", "OPENAI_API_KEY": ""}),
            TestClient(create_app()) as client,
        ):
            self.assertEqual(client.get("/health").json(), {"status": "ok", "planner_configured": False})
            self.assertEqual(client.post("/ask", json={"question": "   "}).status_code, 422)
            self.assertEqual(client.post("/ask", json={"question": "AOV", "as_of": "June"}).status_code, 422)
            response = client.post("/ask", json={"question": "What was June AOV?"})
            self.assertEqual(response.status_code, 503)
            self.assertIn("OPENAI_API_KEY", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
