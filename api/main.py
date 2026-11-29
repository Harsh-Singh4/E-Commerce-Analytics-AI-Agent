"""HTTP API for the e-commerce analytics workflow."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from agent.planning import Planner, PlanningError, create_model_planner, load_model_settings
from agent.tracing import flush_traces, run_agent
from agent.workflow import DEFAULT_AS_OF, AgentResponse, build_graph


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4_000)
    as_of: date = DEFAULT_AS_OF

    @field_validator("question")
    @classmethod
    def strip_question(cls, question: str) -> str:
        question = question.strip()
        if not question:
            raise ValueError("Enter an analytics question.")
        return question


class AskResponse(AgentResponse):
    run_id: str


def create_app(planner: Planner | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.graph = None
        application.state.setup_message = None
        try:
            selected_planner = planner if planner is not None else create_model_planner(load_model_settings())
            application.state.graph = build_graph(selected_planner)
        except PlanningError as error:
            application.state.setup_message = str(error)
        try:
            yield
        finally:
            flush_traces()

    application = FastAPI(title="E-commerce Analytics Agent", lifespan=lifespan)

    @application.get("/health")
    async def health(request: Request) -> dict[str, str | bool]:
        return {"status": "ok", "planner_configured": request.app.state.graph is not None}

    @application.post("/ask", response_model=AskResponse)
    async def ask(payload: AskRequest, request: Request) -> AskResponse:
        graph = request.app.state.graph
        if graph is None:
            raise HTTPException(status_code=503, detail=request.app.state.setup_message)

        run_id = uuid4()
        result = await run_agent(
            graph, payload.question, payload.as_of, run_id=run_id, entrypoint="api",
        )
        return {**result, "run_id": str(run_id)}

    return application


app = create_app()
