import unittest
from pathlib import Path

from mcp_server.query_policy import QueryRejected, validate_query


class QueryPolicyTests(unittest.TestCase):
    def test_glossary_queries_pass(self):
        knowledge = Path(__file__).resolve().parents[1] / "knowledge"
        for path in knowledge.glob("*.md"):
            with self.subTest(document=path.name):
                sql = path.read_text(encoding="utf-8").split("```sql\n")[1].split("\n```")[0]
                self.assertTrue(validate_query(sql))

    def test_rejects_unsupported_statements_and_sources(self):
        queries = (
            "SELECT 1",
            "SELECT order_id FROM analytics.paid_orders; SELECT 1",
            "SELECT order_id FROM analytics.paid_orders FOR UPDATE",
            "SELECT MD5(region) FROM analytics.paid_orders",
            "SELECT o.order_id FROM analytics.paid_orders o JOIN public.orders p USING (order_id)",
        )
        for query in queries:
            with self.subTest(query=query), self.assertRaises(QueryRejected):
                validate_query(query)

    def test_ctes_can_only_reference_earlier_entries(self):
        approved = (
            "WITH base AS (SELECT order_id FROM analytics.paid_orders), "
            "filtered AS (SELECT order_id FROM base WHERE order_id > 0) "
            "SELECT order_id FROM filtered"
        )
        self.assertTrue(validate_query(approved))
        forward_reference = (
            "WITH filtered AS (SELECT order_id FROM base WHERE order_id > 0), "
            "base AS (SELECT order_id FROM analytics.paid_orders) "
            "SELECT order_id FROM filtered"
        )
        with self.assertRaises(QueryRejected):
            validate_query(forward_reference)


if __name__ == "__main__":
    unittest.main()
