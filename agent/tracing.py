"""Send a metadata-only trace for each question when LangSmith is enabled."""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from functools import lru_cache
from uuid import UUID

from langsmith import Client, tracing_context
from langsmith.run_trees import RunTree


_logger = logging.getLogger(__name__)
_active_run: ContextVar[RunTree | None] = ContextVar("analytics_run", default=None)


@lru_cache(maxsize=1)
def _client(api_key: str) -> Client:
    return Client(api_key=api_key, omit_traced_runtime_info=True)


def _trace_client() -> Client | None:
    if os.environ.get("LANGSMITH_TRACING", "").strip().lower() not in {"true", "1"}:
        return None
    key = os.environ.get("LANGSMITH_API_KEY", "").strip()
    if not key:
        return None
    return _client(key)


@contextmanager
def trace_stage(name: str, run_type: str = "chain", *, inputs=None, metadata=None) -> Iterator[RunTree | None]:
    parent = _active_run.get()
    if parent is None:
        yield None
        return
    run = parent.create_child(name, run_type=run_type, inputs=inputs or {}, extra={"metadata": metadata or {}})
    token = _active_run.set(run)
    try:
        yield run
    except Exception:
        if run.end_time is None:
            run.end(error="stage_failed")
        raise
    finally:
        if run.end_time is None:
            run.end()
        _active_run.reset(token)


async def run_agent(graph, question: str, as_of: date, *, run_id: UUID, entrypoint: str, metadata=None) -> dict:
    root = None
    try:
        client = _trace_client()
        if client is not None:
            root = RunTree(
                name="analytics.question",
                id=run_id,
                project_name=os.environ.get("LANGSMITH_PROJECT") or "ecommerce-analytics",
                ls_client=client,
                inputs={"as_of": as_of.isoformat()},
                extra={"metadata": {"entrypoint": entrypoint, **(metadata or {})}},
            )
    except Exception:
        _logger.warning("Could not initialize the LangSmith trace.")

    token = _active_run.set(root)
    try:
        # Explicit spans carry only the metadata selected by this project.
        with tracing_context(enabled=False):
            response = await graph.ainvoke({"question": question, "as_of": as_of}, config={"run_id": run_id})
        if root is not None:
            root.end(
                outputs={
                    "status": response["status"],
                    "document_ids": response["retrieved_doc_ids"],
                    "attempts": response["attempts"],
                    "row_count": len(response["rows"]),
                    "truncated": response["truncated"],
                    "error_code": response["error_code"],
                },
                error=response["error_code"],
            )
        return response
    except Exception:
        if root is not None:
            root.end(error="workflow_error")
        raise
    finally:
        _active_run.reset(token)
        if root is not None and root.end_time is not None:
            try:
                root.post(exclude_child_runs=False)
            except Exception:
                _logger.warning("Could not send the LangSmith trace.")


def flush_traces() -> None:
    try:
        client = _trace_client()
        if client is not None:
            client.flush(timeout=5)
    except Exception:
        _logger.warning("Could not flush LangSmith traces.")
