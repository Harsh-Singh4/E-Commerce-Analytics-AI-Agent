"""Serve the read-only analytics tool over MCP stdio."""

import asyncio
import json
from dataclasses import asdict

from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
    ToolAnnotations,
)

from .query_policy import MAX_SQL_LENGTH, QueryRejected
from .query_runner import MAX_ROWS, QueryExecutionError, run_query


def _object_schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


QUERY_ANALYTICS = Tool(
    name="query_analytics",
    title="Query e-commerce analytics",
    description=(
        "Execute one read-only PostgreSQL SELECT using analytics.paid_orders or "
        f"analytics.paid_order_lines. Results are capped at {MAX_ROWS} rows. "
        "Exact decimal values are returned as strings."
    ),
    input_schema=_object_schema({"sql": {"type": "string", "minLength": 1, "maxLength": MAX_SQL_LENGTH}}),
    output_schema={
        "type": "object",
        "oneOf": [
            _object_schema({
                "columns": {"type": "array", "items": {"type": "string"}},
                "rows": {
                    "type": "array",
                    "maxItems": MAX_ROWS,
                    "items": {"type": "array", "items": {"type": ["string", "boolean", "number", "null"]}},
                },
                "elapsed_ms": {"type": "number", "minimum": 0},
                "truncated": {"type": "boolean"},
            }),
            _object_schema({"error": _object_schema({
                "code": {"type": "string"},
                "message": {"type": "string"},
            })}),
        ],
    },
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)


def _tool_result(payload: dict, *, is_error: bool = False) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload, allow_nan=False))],
        structured_content=payload,
        is_error=is_error,
    )


def _tool_error(code: str, message: str) -> CallToolResult:
    return _tool_result({"error": {"code": code, "message": message}}, is_error=True)


async def _list_tools(
    _context: ServerRequestContext, _params: PaginatedRequestParams | None
) -> ListToolsResult:
    return ListToolsResult(tools=[QUERY_ANALYTICS])


async def _call_tool(_context: ServerRequestContext, params: CallToolRequestParams) -> CallToolResult:
    if params.name != QUERY_ANALYTICS.name:
        return _tool_error("unknown_tool", "Use query_analytics.")

    arguments = params.arguments or {}
    sql = arguments.get("sql")
    if set(arguments) != {"sql"} or not isinstance(sql, str):
        return _tool_error("invalid_arguments", "Provide one string argument named sql.")

    try:
        result = await asyncio.to_thread(run_query, sql)
    except QueryRejected as error:
        return _tool_error("rejected", str(error))
    except QueryExecutionError as error:
        return _tool_error(error.code, str(error))
    return _tool_result(asdict(result))


server = Server("ecommerce-analytics", on_list_tools=_list_tools, on_call_tool=_call_tool)


async def main() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
