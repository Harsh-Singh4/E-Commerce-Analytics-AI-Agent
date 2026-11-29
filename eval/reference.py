"""Load benchmark cases and calculate reference results from the source tables."""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from agent.workflow import DEFAULT_AS_OF
from db.seed_demo import DEMO_DATABASE, run_psql


Metric = Literal["paid_orders", "gross_paid_sales", "average_order_value", "repeat_buyer_pct"]
Group = Literal["month", "region", "category", "product_id"]
ColumnKind = Literal["text", "integer", "decimal"]
Split = Literal["development", "heldout"]
CASE_DIR = Path(__file__).resolve().parent / "cases"

_GROUPS: dict[str, tuple[str, ColumnKind]] = {
    "month": ("TO_CHAR(o.paid_at AT TIME ZONE 'UTC', 'YYYY-MM')", "text"),
    "region": ("c.region", "text"),
    "category": ("p.category", "text"),
    "product_id": ("p.product_id", "integer"),
}


class ReferenceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: date
    end: date
    metrics: tuple[Metric, ...] = Field(min_length=1)
    group_by: Group | None = None
    region: Literal["North", "South", "East", "West"] | None = None
    category: Literal["Accessories", "Electronics", "Home", "Outdoors"] | None = None
    top: int | None = Field(default=None, ge=1, le=200)

    @property
    def uses_lines(self) -> bool:
        return self.category is not None or self.group_by in ("category", "product_id")

    @model_validator(mode="after")
    def check_spec(self) -> Self:
        if self.start >= self.end or len(set(self.metrics)) != len(self.metrics):
            raise ValueError("Reference dates must increase and metrics must be unique.")
        if self.top and not self.group_by:
            raise ValueError("Ranked references need a grouping dimension.")
        if self.uses_lines and set(self.metrics) - {"paid_orders", "gross_paid_sales"}:
            raise ValueError("Line-level references support paid order count and gross paid sales.")
        if "repeat_buyer_pct" in self.metrics and (
            len(self.metrics) > 1 or self.group_by not in (None, "region") or self.top
        ):
            raise ValueError("Repeat buyer share is a standalone metric overall or by region.")
        return self


class BenchmarkCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[DH][0-9]{2}$")
    question: str = Field(min_length=1)
    expected: Literal["answered", "clarification", "unsupported"]
    as_of: date = DEFAULT_AS_OF
    reference: ReferenceSpec | None = None

    @model_validator(mode="after")
    def check_reference(self) -> Self:
        if (self.expected == "answered") != (self.reference is not None):
            raise ValueError("Answerable cases must specify a reference query.")
        return self


@dataclass(frozen=True)
class ReferenceQuery:
    sql: str
    columns: tuple[tuple[str, ColumnKind], ...]
    sort_by: str | None


def load_cases(split: Split) -> list[BenchmarkCase]:
    cases = TypeAdapter(list[BenchmarkCase]).validate_json(
        (CASE_DIR / f"{split}.json").read_text(encoding="utf-8")
    )
    if not cases or len({case.id for case in cases}) != len(cases):
        raise ValueError(f"{split} needs cases with unique IDs.")
    return cases


def reference_query(spec: ReferenceSpec) -> ReferenceQuery:
    source = "public.orders AS o JOIN public.customers AS c ON c.customer_id = o.customer_id"
    filters = [
        "o.status = 'paid'",
        f"o.paid_at >= TIMESTAMPTZ '{spec.start.isoformat()} 00:00:00+00'",
        f"o.paid_at < TIMESTAMPTZ '{spec.end.isoformat()} 00:00:00+00'",
    ]
    if spec.region:
        filters.append(f"c.region = '{spec.region}'")
    if spec.category:
        filters.append(f"p.category = '{spec.category}'")
    where = " AND ".join(filters)

    if spec.metrics == ("repeat_buyer_pct",):
        group = "c.region, " if spec.group_by else ""
        region = "region, " if spec.group_by else ""
        region_group = "\nGROUP BY region" if spec.group_by else ""
        columns: tuple[tuple[str, ColumnKind], ...] = (("repeat_buyer_pct", "decimal"),)
        if spec.group_by:
            columns = (("region", "text"), *columns)
        return ReferenceQuery(
            f"WITH buyers AS (\n"
            f"    SELECT {group}o.customer_id, COUNT(*) AS paid_order_count\n"
            f"    FROM {source}\n    WHERE {where}\n"
            f"    GROUP BY {group}o.customer_id\n"
            ")\n"
            f"SELECT {region}ROUND(100.0 * COUNT(*) FILTER (WHERE paid_order_count >= 2)"
            " / NULLIF(COUNT(*), 0), 2) AS repeat_buyer_pct\n"
            f"FROM buyers{region_group}",
            columns,
            None,
        )

    count, price = "COUNT(*)", "totals.order_total"
    if spec.uses_lines:
        source += (
            "\nJOIN public.order_items AS i ON i.order_id = o.order_id"
            "\nJOIN public.products AS p ON p.product_id = i.product_id"
        )
        count, price = "COUNT(DISTINCT o.order_id)", "i.quantity * i.unit_price"
    elif set(spec.metrics) != {"paid_orders"}:
        source += (
            "\nJOIN LATERAL ("
            "SELECT COALESCE(SUM(i.quantity * i.unit_price), 0.00) AS order_total "
            "FROM public.order_items AS i WHERE i.order_id = o.order_id"
            ") AS totals ON TRUE"
        )
    expressions = {
        "paid_orders": (count, "integer"),
        "gross_paid_sales": (f"COALESCE(SUM({price}), 0.00)", "decimal"),
        "average_order_value": (f"ROUND(AVG({price}), 2)", "decimal"),
    }
    selects = [f"{expressions[metric][0]} AS {metric}" for metric in spec.metrics]
    columns = tuple((metric, expressions[metric][1]) for metric in spec.metrics)
    group_by = ""
    if spec.group_by:
        expression, kind = _GROUPS[spec.group_by]
        selects.insert(0, f"{expression} AS {spec.group_by}")
        columns = ((spec.group_by, kind), *columns)
        group_by = "\nGROUP BY 1"

    sql = f"SELECT {', '.join(selects)}\nFROM {source}\nWHERE {where}{group_by}"
    sort_by = f"{spec.metrics[0]} DESC NULLS LAST, {spec.group_by} ASC" if spec.top else None
    if sort_by:
        sql += f"\nORDER BY {sort_by}\nLIMIT {spec.top}"
    return ReferenceQuery(sql, columns, sort_by)


def fetch_references(cases: list[BenchmarkCase], database: str = DEMO_DATABASE) -> dict[str, list]:
    statements = ["BEGIN READ ONLY;", "SET LOCAL statement_timeout = '20s';"]
    for case in cases:
        if case.reference is None:
            continue
        reference = reference_query(case.reference)
        row = ", ".join(f"results.{name}" for name, _ in reference.columns)
        order = f" ORDER BY {reference.sort_by}" if reference.sort_by else ""
        statements.append(
            f"SELECT json_build_object('id', '{case.id}', 'rows', "
            f"COALESCE(json_agg(json_build_array({row}){order}), '[]'::json))\n"
            f"FROM ({reference.sql}) AS results;"
        )
    output = run_psql(database, "\n".join([*statements, "COMMIT;"]))
    decoded = (json.loads(line, parse_float=Decimal) for line in output.splitlines())
    return {item["id"]: item["rows"] for item in decoded}
