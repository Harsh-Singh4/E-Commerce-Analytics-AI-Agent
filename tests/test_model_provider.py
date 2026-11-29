import asyncio
import os
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from agent.planning import (
    ModelSettings, PlanningError, PlanningRequest, QueryPlan, create_model_planner, load_model_settings,
)
from api.main import create_app


class ModelProviderTests(unittest.TestCase):
    def test_local_gemini_file_configures_api_planner(self):
        with TemporaryDirectory() as work:
            model_file = Path(work) / ".env.model"
            model_file.write_text("ANALYTICS_PROVIDER=gemini\nGOOGLE_API_KEY=test-file-key\n", encoding="utf-8")
            model = Mock()
            model.with_structured_output.return_value.ainvoke = AsyncMock(return_value={
                "parsed": QueryPlan(action="unsupported", sql=None, date_start=None, date_end_exclusive=None,
                                    message="Checkout conversion requires checkout events."),
                "raw": SimpleNamespace(usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18}),
            })
            variable_names = ("ANALYTICS_PROVIDER", "ANALYTICS_MODEL", "GOOGLE_API_KEY", "GEMINI_API_KEY")
            environment = {key: value for key, value in os.environ.items() if key not in variable_names}
            with (
                patch.dict(os.environ, environment, clear=True),
                patch("agent.planning.MODEL_ENV", model_file),
                patch("agent.planning.ChatGoogleGenerativeAI", return_value=model) as gemini,
                TestClient(create_app()) as client,
            ):
                self.assertTrue(client.get("/health").json()["planner_configured"])
                reply = client.post("/ask", json={"question": "What was checkout conversion?"})
                self.assertEqual(reply.status_code, 200)
                self.assertEqual(reply.json()["status"], "unsupported")
                self.assertEqual(gemini.call_args.kwargs["api_key"], "test-file-key")
                self.assertEqual(gemini.call_args.kwargs["model"], "gemini-3.1-flash-lite")
                self.assertFalse(gemini.call_args.kwargs["vertexai"])
                model.with_structured_output.assert_called_once_with(
                    QueryPlan, method="json_schema", include_raw=True,
                )

    def test_environment_overrides_file_and_cli_model_overrides_both(self):
        with TemporaryDirectory() as work:
            model_file = Path(work) / ".env.model"
            model_file.write_text(
                "ANALYTICS_PROVIDER=gemini\nANALYTICS_MODEL=file-model\nGOOGLE_API_KEY=test-file-key\n",
                encoding="utf-8",
            )
            with (
                patch("agent.planning.MODEL_ENV", model_file),
                patch.dict(os.environ, {"ANALYTICS_PROVIDER": "gemini", "ANALYTICS_MODEL": "env-model",
                                        "GOOGLE_API_KEY": "test-env-key"}),
            ):
                settings = load_model_settings("override-model")
        self.assertEqual((settings.provider, settings.model), ("gemini", "override-model"))
        self.assertEqual(settings.api_key, "test-env-key")
        self.assertNotIn("test-env-key", repr(settings))

    def test_missing_gemini_key_reports_the_local_field(self):
        with patch.dict(os.environ, {"ANALYTICS_PROVIDER": "gemini", "GOOGLE_API_KEY": "", "GEMINI_API_KEY": ""}):
            with self.assertRaisesRegex(PlanningError, r"GOOGLE_API_KEY in \.env\.model"):
                load_model_settings()

    def test_gemini_retries_one_service_outage(self):
        provider_error = RuntimeError("model busy")
        underlying = RuntimeError("service unavailable")
        underlying.code = 503
        provider_error.__cause__ = underlying
        result = QueryPlan(
            action="unsupported", sql=None, date_start=None, date_end_exclusive=None, message="No checkout events."
        )
        model = Mock()
        invoke = AsyncMock(side_effect=[provider_error, {"parsed": result, "raw": None}])
        model.with_structured_output.return_value.ainvoke = invoke
        with (
            patch("agent.planning.ChatGoogleGenerativeAI", return_value=model),
            patch("agent.planning.sleep", new_callable=AsyncMock) as delay,
        ):
            plan = create_model_planner(ModelSettings("gemini", "gemini-3.1-flash-lite", "test-key"))
            request = PlanningRequest("Checkout conversion?", date(2025, 7, 1), (), None, None)
            self.assertEqual(asyncio.run(plan(request)), result)
        self.assertEqual(invoke.await_count, 2)
        delay.assert_awaited_once()

    def test_gemini_reports_a_quota_error_without_retrying(self):
        limited = RuntimeError("quota details")
        limited.code = 429
        model = Mock()
        invoke = AsyncMock(side_effect=limited)
        model.with_structured_output.return_value.ainvoke = invoke
        with patch("agent.planning.ChatGoogleGenerativeAI", return_value=model):
            plan = create_model_planner(ModelSettings("gemini", "gemini-3.1-flash-lite", "test-key"))
            request = PlanningRequest("Checkout conversion?", date(2025, 7, 1), (), None, None)
            with self.assertRaises(PlanningError) as failure:
                asyncio.run(plan(request))
        self.assertEqual(failure.exception.code, "model_rate_limited")
        invoke.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
