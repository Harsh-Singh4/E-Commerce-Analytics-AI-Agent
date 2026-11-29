"""Execute a validated analytics SELECT with restricted PostgreSQL credentials."""

import argparse
import json
import math
import os
import sys
from dataclasses import asdict, dataclass
from datetime import date, time
from pathlib import Path
from time import perf_counter

import psycopg
from psycopg.errors import QueryCanceled

from .query_policy import MAX_SQL_LENGTH, QueryRejected, validate_query


MAX_ROWS = 200
TIMEOUT_SECONDS = 3
READER_ENV = Path(__file__).resolve().parents[1] / ".env.reader"
JsonCell = str | bool | int | float | None


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list[JsonCell]]
    elapsed_ms: float
    truncated: bool


class QueryExecutionError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _reader_password() -> str:
    try:
        settings = dict(
            line.split("=", 1)
            for line in READER_ENV.read_text(encoding="ascii").splitlines()
            if "=" in line and not line.lstrip().startswith("#")
        )
    except (OSError, ValueError):
        raise QueryExecutionError("reader_config", "Set up the database reader before running queries.") from None
    if (
        settings.get("ANALYTICS_DB_NAME") != "ecommerce_demo"
        or settings.get("ANALYTICS_DB_USER") != "ecommerce_reader"
        or not settings.get("ANALYTICS_DB_PASSWORD")
    ):
        raise QueryExecutionError("reader_config", "The database reader settings are incomplete.")
    return settings["ANALYTICS_DB_PASSWORD"]


def _json_cell(value) -> JsonCell:
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def run_query(sql: str) -> QueryResult:
    """Return at most 200 rows. Decimal values are strings to preserve precision."""
    statement = validate_query(sql)
    password = _reader_password()
    started = perf_counter()
    try:
        connection = psycopg.connect(
            host="127.0.0.1",
            port=os.environ.get("ANALYTICS_DB_PORT", "5432"),
            dbname="ecommerce_demo",
            user="ecommerce_reader",
            password=password,
            connect_timeout=TIMEOUT_SECONDS,
            options="-c search_path=pg_catalog -c timezone=UTC",
        )
    except psycopg.Error:
        raise QueryExecutionError("database_unavailable", "Could not connect to the demo database as the reader.") from None

    try:
        with connection:
            connection.read_only = True
            connection.execute(f"SET LOCAL statement_timeout = '{TIMEOUT_SECONDS}s'")
            with connection.cursor(name="analytics_result") as cursor:
                cursor.execute(statement)
                rows = cursor.fetchmany(MAX_ROWS + 1)
                columns = [column.name for column in cursor.description or ()]
    except QueryCanceled:
        raise QueryExecutionError("timeout", f"The query exceeded the {TIMEOUT_SECONDS}-second limit.") from None
    except psycopg.Error:
        raise QueryExecutionError("query_failed", "The database could not run this query.") from None

    return QueryResult(
        columns=columns,
        rows=[[_json_cell(value) for value in row] for row in rows[:MAX_ROWS]],
        elapsed_ms=round((perf_counter() - started) * 1000, 1),
        truncated=len(rows) > MAX_ROWS,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a read-only query on the demo analytics views.")
    parser.add_argument("sql", nargs="?", help="SQL statement, or pipe it in from stdin")
    args = parser.parse_args()
    try:
        result = run_query(args.sql if args.sql is not None else sys.stdin.read(MAX_SQL_LENGTH + 1))
    except (QueryRejected, QueryExecutionError) as error:
        code = error.code if isinstance(error, QueryExecutionError) else "rejected"
        print(json.dumps({"error": code, "message": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(asdict(result), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
