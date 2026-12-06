"""LangGraph workflow for retrieving context, planning, and running a query."""

from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import partial
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from mcp_server.query_runner import JsonCell, QueryExecutionError, QueryResult

from .mcp_client import query_via_mcp
from .planning import Planner, PlanningError, PlanningRequest
from .retrieval import KnowledgeDocument, retrieve
from .tracing import trace_stage


DEFAULT_AS_OF = date(2025, 7, 1)
MAX_QUERY_ATTEMPTS = 2
QueryTool = Callable[[str], Awaitable[QueryResult]]
Retriever = Callable[[str], tuple[KnowledgeDocument, ...]]
_USD_COLUMNS = {"average_order_value", "gross_paid_sales", "order_total", "line_total", "unit_price"}


class AgentInput(TypedDict):
    question: str
    as_of: date


class AgentSource(TypedDict):
    id: str
    title: str
    text: str


class AgentResponse(TypedDict):
    status: Literal["answered", "clarification", "unsupported", "error"]
    answer: str
    retrieved_doc_ids: list[str]
    sources: list[AgentSource]
    sql: str | None
    date_start: str | None
    date_end_exclusive: str | None
    columns: list[str]
    rows: list[list[JsonCell]]
    elapsed_ms: float | None
    truncated: bool
    attempts: int
    error_code: str | None


class _AgentState(AgentInput, AgentResponse, total=False):
    documents: tuple[KnowledgeDocument, ...]
    feedback: str | None


def _retrieval_state(documents: tuple[KnowledgeDocument, ...]) -> dict:
    return {
        "documents": documents,
        "retrieved_doc_ids": [document.id for document in documents],
        "sources": [
            {"id": document.id, "title": document.title, "text": document.text}
            for document in documents
        ],
        "sql": None,
        "date_start": None,
        "date_end_exclusive": None,
        "columns": [],
        "rows": [],
        "elapsed_ms": None,
        "truncated": False,
        "attempts": 0,
        "error_code": None,
        "feedback": None,
    }


def _display_value(column: str, value: JsonCell) -> str:
    if value is None:
        return "unavailable"
    if column in _USD_COLUMNS:
        try:
            return f"${Decimal(str(value)):,.2f}"
        except InvalidOperation:
            return str(value)
    if column.endswith("_pct"):
        return f"{value}%"
    return str(value)


def _respond(state: _AgentState) -> dict:
    if state["error_code"]:
        return {"status": "error", "answer": state["feedback"] or "The analytics query failed."}

    last_day = date.fromisoformat(state["date_end_exclusive"]) - timedelta(days=1)
    period = f"{state['date_start']} through {last_day.isoformat()} UTC"
    rows = state["rows"]
    if not rows or (len(rows) == 1 and all(value is None for value in rows[0])):
        answer = f"No result is available for {period}."
    elif len(rows) == 1:
        fields = [
            f"{column.replace('_', ' ')}: {_display_value(column, value)}"
            for column, value in zip(state["columns"], rows[0], strict=True)
        ]
        answer = f"For {period}, {', '.join(fields)}."
    else:
        answer = f"Returned {len(rows)} rows for {period}."
    if state["truncated"]:
        answer += " The result is truncated. Narrow the date range or request a summary."
    return {"status": "answered", "answer": answer}


def _after_plan(state: _AgentState) -> Literal["query", "__end__"]:
    return "query" if state["sql"] else END


def _after_query(state: _AgentState) -> Literal["plan", "respond"]:
    if state["error_code"] == "query_failed" and state["attempts"] < MAX_QUERY_ATTEMPTS:
        return "plan"
    return "respond"


def build_graph(
    planner: Planner,
    query_tool: QueryTool = query_via_mcp,
    *,
    retriever: Retriever = partial(retrieve, include_schema=True),
):
    """Compile the workflow. The caller supplies a planner and can reuse the graph."""

    def retrieve_context(state: AgentInput) -> dict:
        with trace_stage("retrieve", "retriever") as span:
            update = _retrieval_state(retriever(state["question"]))
            if span is not None:
                span.end(outputs={"document_ids": update["retrieved_doc_ids"]})
            return update

    async def plan(state: _AgentState) -> dict:
        if not state["question"].strip():
            return {"status": "clarification", "answer": "What would you like to know about paid sales or orders?"}
        with trace_stage("plan", inputs={"repair": state["attempts"] > 0}) as span:
            try:
                decision = await planner(PlanningRequest(
                    question=state["question"],
                    as_of=state["as_of"],
                    documents=state["documents"],
                    previous_sql=state["sql"],
                    feedback=state["feedback"],
                ))
            except PlanningError as error:
                if span is not None:
                    span.end(error=error.code)
                return {
                    "status": "error", "answer": str(error), "error_code": error.code,
                    "sql": None, "date_start": None, "date_end_exclusive": None,
                }
            if span is not None:
                span.end(outputs={"action": decision.action})

        if decision.action != "query" or not state["documents"]:
            status = decision.action if decision.action != "query" else "clarification"
            return {
                "status": status,
                "answer": decision.message or "Which supported sales or order metric would you like to check?",
                "sql": None, "date_start": None, "date_end_exclusive": None, "error_code": None,
            }
        return {
            "sql": decision.sql,
            "date_start": decision.date_start.isoformat(),
            "date_end_exclusive": decision.date_end_exclusive.isoformat(),
        }

    async def query(state: _AgentState) -> dict:
        attempts = state["attempts"] + 1
        with trace_stage("mcp.query_analytics", "tool", inputs={"attempt": attempts}) as span:
            try:
                result = await query_tool(state["sql"])
            except QueryExecutionError as error:
                if span is not None:
                    span.end(outputs={"error_code": error.code}, error=error.code)
                return {"attempts": attempts, "error_code": error.code, "feedback": str(error)}
            if span is not None:
                span.end(outputs={
                    "row_count": len(result.rows),
                    "database_elapsed_ms": result.elapsed_ms,
                    "truncated": result.truncated,
                })
        return {
            "attempts": attempts,
            "columns": result.columns,
            "rows": result.rows,
            "elapsed_ms": result.elapsed_ms,
            "truncated": result.truncated,
            "error_code": None,
            "feedback": None,
        }

    def respond(state: _AgentState) -> dict:
        with trace_stage("respond") as span:
            update = _respond(state)
            if span is not None:
                span.end(outputs={"status": update["status"]})
            return update

    graph = StateGraph(_AgentState, input_schema=AgentInput, output_schema=AgentResponse)
    graph.add_node("retrieve", retrieve_context)
    graph.add_node("plan", plan)
    graph.add_node("query", query)
    graph.add_node("respond", respond)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "plan")
    graph.add_conditional_edges("plan", _after_plan)
    graph.add_conditional_edges("query", _after_query)
    graph.add_edge("respond", END)
    return graph.compile()
