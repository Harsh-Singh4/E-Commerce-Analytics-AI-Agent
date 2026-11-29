"""Call the analytics database tool through its local MCP process."""

import os
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

from mcp_server.query_runner import QueryExecutionError, QueryResult


PROJECT_ROOT = Path(__file__).resolve().parents[1]


async def query_via_mcp(sql: str) -> QueryResult:
    port = os.environ.get("ANALYTICS_DB_PORT")
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=PROJECT_ROOT,
        env={"ANALYTICS_DB_PORT": port} if port else None,
    )
    try:
        async with Client(parameters, read_timeout_seconds=15) as client:
            response = await client.call_tool("query_analytics", {"sql": sql})
    except Exception:
        raise QueryExecutionError("mcp_unavailable", "Could not reach the local analytics query tool.") from None

    payload = response.structured_content
    if isinstance(payload, dict):
        if not response.is_error:
            return QueryResult(**payload)
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("code"), str) and isinstance(error.get("message"), str):
            raise QueryExecutionError(error["code"], error["message"])
    raise QueryExecutionError("invalid_tool_result", "The analytics query tool returned an unexpected response.")
