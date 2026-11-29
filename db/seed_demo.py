"""Run from the project environment after starting PostgreSQL with Docker Compose."""

import csv
import io
import random
import subprocess
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEMO_DATABASE = "ecommerce_demo"
SEED = 42
ORDERS_PER_MONTH = (240, 260, 280, 300, 320, 360)
TABLE_COLUMNS = {
    "customers": ("customer_id", "region"),
    "products": ("product_id", "category"),
    "orders": ("order_id", "customer_id", "status", "ordered_at", "paid_at"),
    "order_items": ("line_id", "order_id", "product_id", "quantity", "unit_price"),
}


def generate_rows():
    rng = random.Random(SEED)
    regions = ("North", "South", "East", "West")
    categories = ("Accessories", "Electronics", "Home", "Outdoors")
    customers = [(number, rng.choice(regions)) for number in range(1, 401)]
    products = [(number, category) for number, category in enumerate(categories * 9, 1)]
    customer_ids = [number for number, _ in customers]
    product_ids = [number for number, _ in products]
    prices = {
        number: Decimal(rng.randint(800, 24_000)).scaleb(-2)
        for number in product_ids
    }
    orders = []
    items = []

    for month, order_count in enumerate(ORDERS_PER_MONTH, 1):
        start = datetime(2025, month, 1, tzinfo=UTC)
        end = datetime(2025, month + 1, 1, tzinfo=UTC)
        month_minutes = (end - start) // timedelta(minutes=1)

        for _ in range(order_count):
            order_id = len(orders) + 1
            customer_id = rng.choice(customer_ids)
            status = rng.choices(("paid", "canceled", "pending"), (88, 9, 3))[0]
            # Reserve the last 90 minutes for payment so both timestamps stay in the month.
            ordered_at = start + timedelta(minutes=rng.randrange(month_minutes - 90))
            paid_at = None
            if status == "paid":
                paid_at = ordered_at + timedelta(minutes=rng.randint(1, 90))
            orders.append((order_id, customer_id, status, ordered_at, paid_at))

            for product_id in rng.sample(product_ids, rng.randint(1, 4)):
                items.append((len(items) + 1, order_id, product_id, rng.randint(1, 3), prices[product_id]))

    return {"customers": customers, "products": products, "orders": orders, "order_items": items}


def run_psql(database, sql):
    result = subprocess.run(
        [
            "docker", "compose", "exec", "-T", "postgres", "sh", "-c",
            'if [ "$POSTGRES_DB" = "$1" ]; then '
            'echo "The demo and default databases must have different names." >&2; exit 1; fi; '
            'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -XqAt -v ON_ERROR_STOP=1 '
            '-h 127.0.0.1 -U "$POSTGRES_USER" -d "$2"',
            "psql", DEMO_DATABASE, database,
        ],
        cwd=PROJECT_ROOT,
        input=sql.encode("utf-8"),
        stdout=subprocess.PIPE,
        check=True,
    )
    return result.stdout.decode("utf-8").strip()


def load_demo(rows):
    run_psql(
        "postgres",
        rf"""
        SELECT pg_advisory_lock(20250106);
        SELECT 'CREATE DATABASE {DEMO_DATABASE}'
        WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '{DEMO_DATABASE}')
        \gexec
        """,
    )
    db_directory = PROJECT_ROOT / "db"
    schema = (db_directory / "001_schema.sql").read_text(encoding="utf-8")
    views = (db_directory / "002_analytics_views.sql").read_text(encoding="utf-8")
    tables = [f"public.{table}" for table in TABLE_COLUMNS]
    empty_check = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {table})" for table in tables)
    count_queries = ", ".join(f"(SELECT count(*) FROM {table})" for table in tables)

    script = io.StringIO()
    script.write(
        "SELECT pg_advisory_lock(20250106);\n"
        "SET search_path = public;\n"
        "SELECT to_regclass('public.customers') IS NULL AS needs_schema\n"
        "\\gset\n"
        "\\if :needs_schema\n"
        f"{schema.rstrip()}\n"
        "\\endif\n"
        f"{views.rstrip()}\n"
        "BEGIN;\n"
        f"LOCK TABLE {', '.join(tables)} IN SHARE ROW EXCLUSIVE MODE;\n"
    )
    writer = csv.writer(script, lineterminator="\n")
    matches = []
    for table, columns in TABLE_COLUMNS.items():
        column_list = ", ".join(columns)
        staged_table = f"pg_temp.seed_{table}"
        script.write(
            f"CREATE TEMP TABLE seed_{table} (LIKE public.{table}) ON COMMIT DROP;\n"
            f"COPY {staged_table} ({column_list}) FROM STDIN WITH (FORMAT csv);\n"
        )
        writer.writerows(rows[table])
        script.write("\\.\n")
        matches.append(
            f"NOT EXISTS (SELECT {column_list} FROM {staged_table} "
            f"EXCEPT SELECT {column_list} FROM public.{table})"
        )

    script.write(f"SELECT {empty_check} AS demo_empty\n\\gset\n\\if :demo_empty\n")
    for table, columns in TABLE_COLUMNS.items():
        column_list = ", ".join(columns)
        script.write(
            f"INSERT INTO public.{table} ({column_list}) "
            f"SELECT {column_list} FROM pg_temp.seed_{table};\n"
        )
    script.write(
        "\\echo Loaded demo data.\n"
        "\\else\n"
        "\\echo Demo database already contains data. Existing rows were kept.\n"
        "\\endif\n"
        f"SELECT {count_queries}, {' AND '.join(matches)};\n"
        "COMMIT;\n"
    )

    message, verification = run_psql(DEMO_DATABASE, script.getvalue()).splitlines()
    counts, matches_seed = verification.rsplit("|", 1)
    expected = "|".join(str(len(rows[table])) for table in TABLE_COLUMNS)
    if counts != expected or matches_seed != "t":
        raise SystemExit(
            f"Demo data differs from seed {SEED}. Row counts: {counts}, expected: {expected}."
        )
    print(f"{DEMO_DATABASE}: {message}")
    print(", ".join(f"{len(rows[table]):,} {table}" for table in TABLE_COLUMNS))


if __name__ == "__main__":
    load_demo(generate_rows())
