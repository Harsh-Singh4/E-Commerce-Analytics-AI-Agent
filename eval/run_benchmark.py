"""Score analytics questions against independent PostgreSQL reference queries."""

import argparse
import asyncio
import json
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from math import ceil
from statistics import median
from time import perf_counter
from uuid import uuid4

from agent.planning import PlanningError, create_model_planner, load_model_settings
from agent.retrieval import load_documents
from agent.tracing import flush_traces, run_agent
from agent.workflow import AgentResponse, build_graph

from .reference import BenchmarkCase, ColumnKind, fetch_references, load_cases, reference_query


def _normalized_cell(value, kind: ColumnKind):
    if value is None:
        return None
    if kind == "text":
        if not isinstance(value, str):
            raise ValueError("Expected text.")
        return value
    if isinstance(value, bool):
        raise ValueError("Expected a number.")
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Expected a finite number.")
    if kind == "integer":
        if number != number.to_integral_value():
            raise ValueError("Expected a whole number.")
        return number
    return number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rows_match(expected: list, actual: list, kinds: tuple[ColumnKind, ...], *, ordered: bool) -> bool:
    def normalize(rows):
        return [tuple(_normalized_cell(value, kind) for value, kind in zip(row, kinds, strict=True)) for row in rows]

    try:
        wanted, received = normalize(expected), normalize(actual)
    except (InvalidOperation, TypeError, ValueError):
        return False
    return wanted == received if ordered else Counter(wanted) == Counter(received)


def score_case(
    case: BenchmarkCase, expected_rows: list | None, result: AgentResponse, elapsed_ms: float
) -> dict:
    record = {
        "id": case.id,
        "expected_status": case.expected,
        "status": result["status"],
        "latency_ms": round(elapsed_ms, 1),
        "attempts": result["attempts"],
        "error_code": result["error_code"],
        "answer": result["answer"],
        "retrieved_doc_ids": result["retrieved_doc_ids"],
    }
    if case.reference is None:
        record["passed"] = (
            result["status"] == case.expected
            and result["attempts"] == 0
            and result["sql"] is None
            and bool(result["answer"].strip())
        )
        return record

    reference = reference_query(case.reference)
    kinds = tuple(kind for _, kind in reference.columns)
    result_matches = (
        result["status"] == "answered"
        and not result["truncated"]
        and len(result["columns"]) == len(kinds)
        and rows_match(expected_rows, result["rows"], kinds, ordered=reference.sort_by is not None)
    )
    dates_match = (
        result["status"] == "answered"
        and result["date_start"] == case.reference.start.isoformat()
        and result["date_end_exclusive"] == case.reference.end.isoformat()
    )
    record.update(
        result_matches=result_matches,
        date_window_matches=dates_match,
        passed=result_matches and dates_match,
    )
    if not record["passed"]:
        record.update(
            expected_columns=[column for column, _ in reference.columns],
            expected_rows=expected_rows,
            actual_columns=result["columns"],
            actual_rows=result["rows"],
            expected_window=[case.reference.start.isoformat(), case.reference.end.isoformat()],
            actual_window=[result["date_start"], result["date_end_exclusive"]],
        )
    return record


def _accuracy(correct: int, total: int) -> dict:
    return {
        "correct": correct,
        "total": total,
        "accuracy_pct": round(100 * correct / total, 2) if total else None,
    }


def summarize(records: list[dict]) -> dict:
    groups = {
        status: [row for row in records if row["expected_status"] == status]
        for status in ("answered", "clarification", "unsupported")
    }
    answerable = groups["answered"]
    clarifications = groups["clarification"]
    unsupported = groups["unsupported"]
    latencies = sorted(row["latency_ms"] for row in records)
    return {
        "all_cases": _accuracy(sum(row["passed"] for row in records), len(records)),
        "sql_result_accuracy": _accuracy(sum(row["result_matches"] for row in answerable), len(answerable)),
        "answerable_with_correct_dates": _accuracy(sum(row["passed"] for row in answerable), len(answerable)),
        "clarification_accuracy": _accuracy(sum(row["passed"] for row in clarifications), len(clarifications)),
        "unsupported_accuracy": _accuracy(sum(row["passed"] for row in unsupported), len(unsupported)),
        "latency_ms": {
            "p50": round(median(latencies), 1),
            "p95": latencies[ceil(0.95 * len(latencies)) - 1],
        } if latencies else {"p50": None, "p95": None},
    }


async def run_suite(graph, cases: list[BenchmarkCase], references: dict[str, list], *, context: str) -> dict:
    records = []
    stopped_reason = None
    for case in cases:
        run_id = uuid4()
        started = perf_counter()
        try:
            result = await run_agent(
                graph, case.question, case.as_of, run_id=run_id, entrypoint="benchmark",
                metadata={"case_id": case.id, "context": context},
            )
        except Exception:
            result = {
                "status": "error", "answer": "", "sql": None, "attempts": 0, "columns": [],
                "rows": [], "truncated": False, "date_start": None, "date_end_exclusive": None,
                "error_code": "workflow_error", "retrieved_doc_ids": [], "sources": [], "elapsed_ms": None,
            }
        elapsed_ms = (perf_counter() - started) * 1_000
        record = score_case(case, references.get(case.id), result, elapsed_ms)
        record["run_id"] = str(run_id)
        records.append(record)
        print(f"{case.id} {'pass' if record['passed'] else 'fail'} ({elapsed_ms:.0f} ms)", file=sys.stderr)
        if record["error_code"] in {"model_rate_limited", "model_auth_failed"}:
            stopped_reason = record["error_code"]
            break
    return {
        "requested_cases": len(cases),
        "attempted_cases": len(records),
        "stopped_reason": stopped_reason,
        "summary": summarize(records),
        "cases": records,
    }


async def _benchmark(planner, cases, references, context):
    schema = tuple(doc for doc in load_documents().values() if doc.id.startswith("view."))
    modes = ("rag", "schema-only") if context == "both" else (context,)
    reports = {}
    for mode in modes:
        print(f"Running {mode}", file=sys.stderr)
        graph = build_graph(planner) if mode == "rag" else build_graph(planner, retriever=lambda _: schema)
        reports[mode] = await run_suite(graph, cases, references, context=mode)
        if reports[mode]["stopped_reason"]:
            break
    return reports


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark the analytics agent against reference SQL.")
    parser.add_argument("--split", choices=("development", "heldout"), default="development")
    parser.add_argument("--context", choices=("rag", "schema-only", "both"), default="rag")
    parser.add_argument("--model", help="Override the model configured by ANALYTICS_MODEL.")
    parser.add_argument("--references-only", action="store_true", help="Run the reference SQL without calling a model.")
    args = parser.parse_args()
    try:
        settings = None if args.references_only else load_model_settings(args.model)
        planner = create_model_planner(settings) if settings is not None else None
        cases = load_cases(args.split)
        references = fetch_references(cases)
    except PlanningError as error:
        print(str(error), file=sys.stderr)
        return 1
    if set(references) != {case.id for case in cases if case.reference is not None}:
        raise RuntimeError("PostgreSQL returned an incomplete set of reference results.")

    report = {"split": args.split, "case_count": len(cases)}
    if args.references_only:
        report["references"] = {
            case.id: {"sql": reference_query(case.reference).sql, "rows": references[case.id]}
            for case in cases if case.reference is not None
        }
    else:
        report["provider"] = settings.provider
        report["model"] = settings.model
        try:
            report["runs"] = asyncio.run(_benchmark(planner, cases, references, args.context))
        finally:
            flush_traces()
    print(json.dumps(report, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
