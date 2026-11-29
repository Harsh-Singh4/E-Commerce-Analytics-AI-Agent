"""Run an analytics question from the command line."""

import argparse
import asyncio
import json
import sys
from datetime import date
from uuid import uuid4

from .planning import PlanningError, create_model_planner, load_model_settings
from .tracing import flush_traces, run_agent
from .workflow import DEFAULT_AS_OF, build_graph


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the e-commerce analytics agent a question.")
    parser.add_argument("question")
    parser.add_argument("--as-of", type=date.fromisoformat, default=DEFAULT_AS_OF)
    parser.add_argument("--model", help="Override the model configured by ANALYTICS_MODEL.")
    args = parser.parse_args()

    try:
        graph = build_graph(create_model_planner(load_model_settings(args.model)))
    except PlanningError as error:
        print(str(error), file=sys.stderr)
        return 1

    run_id = uuid4()
    try:
        response = asyncio.run(run_agent(graph, args.question, args.as_of, run_id=run_id, entrypoint="cli"))
    finally:
        flush_traces()
    print(json.dumps({**response, "run_id": str(run_id)}, indent=2))
    return int(response["status"] == "error")


if __name__ == "__main__":
    raise SystemExit(main())
