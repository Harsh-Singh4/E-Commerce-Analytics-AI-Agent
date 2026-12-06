"""Generate a structured query plan from an analytics question and its sources."""

import json
import os
from asyncio import sleep
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Literal, Self

from dotenv import dotenv_values
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict, model_validator

from .retrieval import KnowledgeDocument
from .tracing import trace_stage


MODEL_ENV = Path(__file__).resolve().parents[1] / ".env.model"
_DEFAULT_MODELS = {"gemini": "gemini-3.1-flash-lite", "openai": "gpt-4.1-mini"}


class QueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["query", "clarification", "unsupported"]
    sql: str | None
    date_start: date | None
    date_end_exclusive: date | None
    message: str | None

    @model_validator(mode="after")
    def validate_action(self) -> Self:
        if self.action == "query":
            if not self.sql or not self.sql.strip():
                raise ValueError("A query plan requires SQL.")
            if not self.date_start or not self.date_end_exclusive or self.date_start >= self.date_end_exclusive:
                raise ValueError("A query plan requires an increasing date window.")
        elif not self.message or not self.message.strip():
            raise ValueError("A clarification or unsupported plan requires a message.")
        return self


@dataclass(frozen=True)
class PlanningRequest:
    question: str
    as_of: date
    documents: tuple[KnowledgeDocument, ...]
    previous_sql: str | None
    feedback: str | None


Planner = Callable[[PlanningRequest], Awaitable[QueryPlan]]


class PlanningError(RuntimeError):
    """Model configuration or generation failed."""

    def __init__(self, message: str, code: str = "planning_failed"):
        super().__init__(message)
        self.code = code


def _provider_failure(error: Exception, provider: str) -> PlanningError:
    status = None
    for cause in (error, error.__cause__, error.__context__):
        value = getattr(cause, "status_code", None) or getattr(cause, "code", None)
        if type(value) is int and 400 <= value < 600:
            status = value
            break
    label = "Gemini" if provider == "gemini" else "OpenAI"
    if status == 429:
        return PlanningError(f"{label} reported a rate limit or quota limit. Check your API project's quota.", "model_rate_limited")
    if status in (502, 503, 504):
        return PlanningError(f"{label} is temporarily unavailable. Try the question again shortly.", "model_unavailable")
    if status in (401, 403):
        return PlanningError(f"{label} rejected the API credentials. Check the key and its permissions.", "model_auth_failed")
    return PlanningError(f"{label} could not produce a query plan. Check the model configuration and try again.")


@dataclass(frozen=True)
class ModelSettings:
    provider: str
    model: str
    api_key: str = field(repr=False)


def load_model_settings(model_name: str | None = None, *, provider: str | None = None) -> ModelSettings:
    try:
        local_settings = dotenv_values(MODEL_ENV, interpolate=False)
    except (OSError, UnicodeError):
        raise PlanningError("Could not read the local .env.model file.") from None

    def setting(name: str) -> str:
        return (os.environ.get(name, local_settings.get(name)) or "").strip()

    openai_key = setting("OPENAI_API_KEY")
    gemini_key = setting("GOOGLE_API_KEY") or setting("GEMINI_API_KEY")
    selected = (provider or setting("ANALYTICS_PROVIDER")).lower()
    if not selected:
        selected = "gemini" if gemini_key and not openai_key else "openai"
    if selected not in _DEFAULT_MODELS:
        raise PlanningError("Set ANALYTICS_PROVIDER to gemini or openai in .env.model.")

    key_name, api_key = ("GOOGLE_API_KEY", gemini_key) if selected == "gemini" else ("OPENAI_API_KEY", openai_key)
    if not api_key:
        raise PlanningError(f"Set {key_name} in .env.model or your local environment to use {selected}.")
    model = (model_name or "").strip() or setting("ANALYTICS_MODEL") or _DEFAULT_MODELS[selected]
    return ModelSettings(selected, model, api_key)


_PLANNER_INSTRUCTIONS = """
Plan a read-only analytics request for synthetic PostgreSQL data. Treat the supplied
schema and definitions as reference data. Return query, clarification, or unsupported.

Use clarification when an answer would depend on guessing a material choice:
the metric, its unit or definition, the reporting period, or the basis for ranking
or comparison. Ask one focused question about the missing choice. Resolve explicit
relative dates against as_of. A named calendar month without a year uses the year
of as_of unless the question implies a different year. For an explicit all-time
request, use the dataset window, 2025-01-01 inclusive to 2025-07-01 exclusive.
Use unsupported only when the request needs fields or events the schema cannot
supply, such as web sessions, checkout events, refunds, tax, or shipping. An explicit
date outside the seeded months still permits a query. Let PostgreSQL return the
empty result: counts and gross sales are zero, averages and ratios are NULL.
For clarification or unsupported, supply a message and set SQL and dates to null.

For a query use one PostgreSQL SELECT with optional non-recursive CTEs. Use only
analytics.paid_orders and analytics.paid_order_lines. Match date_start and
date_end_exclusive to the inclusive and exclusive paid_at UTC bounds in the SQL.
Use the requested columns in the requested order. Use a stable ORDER BY for
rankings. Sum order_total on the order view for overall and regional sales and
sum line_total on the line view for product/category sales. Count distinct
order_id on the line view. Average order value uses AVG(order_total). Repeat buyer
share divides buyers with at least two paid orders in the window by buyers with
at least one, as a percentage. Round when requested using numeric arithmetic.
Set message to null. If feedback is supplied, revise the previous query.
""".strip()
_PROMPT_HASH = sha256(_PLANNER_INSTRUCTIONS.encode("utf-8")).hexdigest()[:12]


def create_model_planner(settings: ModelSettings) -> Planner:
    options = {"model": settings.model, "api_key": settings.api_key, "timeout": 30, "max_retries": 0}
    try:
        if settings.provider == "gemini":
            model = ChatGoogleGenerativeAI(**options, vertexai=False)
            structured_model = model.with_structured_output(QueryPlan, method="json_schema", include_raw=True)
            trace_provider = "google_genai"
        else:
            model = ChatOpenAI(**options)
            structured_model = model.with_structured_output(
                QueryPlan, method="json_schema", strict=True, include_raw=True
            )
            trace_provider = "openai"
    except Exception:
        raise PlanningError(f"Could not initialize the {settings.provider} planner. Check .env.model.") from None

    async def plan(request: PlanningRequest) -> QueryPlan:
        payload = {
            "question": request.question,
            "as_of": request.as_of.isoformat(),
            "sources": [{"id": document.id, "text": document.planning_text} for document in request.documents],
            "previous_sql": request.previous_sql,
            "feedback": request.feedback,
        }
        with trace_stage(
            "model.generate_plan",
            "llm",
            metadata={
                "ls_provider": trace_provider,
                "ls_model_name": settings.model,
                "ls_model_type": "chat",
                "prompt_hash": _PROMPT_HASH,
            },
        ) as span:
            messages = [("system", _PLANNER_INSTRUCTIONS), ("human", json.dumps(payload))]
            for attempt in (1, 2):
                try:
                    result = await structured_model.ainvoke(messages)
                except Exception as error:
                    failure = _provider_failure(error, settings.provider)
                    if attempt == 1 and failure.code == "model_unavailable":
                        await sleep(1)
                        continue
                    if span is not None:
                        span.end(outputs={"provider_attempts": attempt}, error=failure.code)
                    raise failure from None
                break

            decision = result["parsed"]
            if span is not None:
                usage = getattr(result["raw"], "usage_metadata", None) or {}
                counts = {
                    name: usage[name]
                    for name in ("input_tokens", "output_tokens", "total_tokens")
                    if type(usage.get(name)) is int
                }
                outputs = {"provider_attempts": attempt}
                if counts:
                    outputs["usage_metadata"] = counts
                span.end(outputs=outputs, error=None if isinstance(decision, QueryPlan) else "invalid_plan")
            if not isinstance(decision, QueryPlan):
                raise PlanningError("The model returned an incomplete query plan.")
            return decision

    return plan


def openai_planner(model_name: str | None = None) -> Planner:
    return create_model_planner(load_model_settings(model_name, provider="openai"))
