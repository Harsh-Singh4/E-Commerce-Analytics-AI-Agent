import unittest

from agent.retrieval import retrieve


class RetrievalTests(unittest.TestCase):
    def test_paraphrases_return_the_kpi_and_its_schema(self):
        cases = {
            "What was average basket value?": ("kpi.average_order_value", "view.paid_orders"),
            "What was basket size in dollars?": ("kpi.average_order_value", "view.paid_orders"),
            "Average value of paid orders": ("kpi.average_order_value", "view.paid_orders"),
            "Share of customers who bought again": ("kpi.repeat_buyer_share", "view.paid_orders"),
            "How many orders did we have?": ("kpi.paid_orders", "view.paid_orders"),
            "Show gross sales by customer region": ("kpi.gross_paid_sales", "view.paid_orders"),
            "Show sales by customer region and category": ("kpi.gross_paid_sales", "view.paid_order_lines"),
            "Paid order volume by product": ("kpi.paid_orders", "view.paid_order_lines"),
            "Show the columns in analytics.paid_orders": ("view.paid_orders",),
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                matches = retrieve(question)
                self.assertEqual(tuple(document.id for document in matches), expected)
                self.assertTrue(all(document.title and "ID: " + document.id in document.text for document in matches))

    def test_multi_metric_questions_share_schema_context(self):
        result = retrieve("Compare average basket value and paid order volume.")
        self.assertEqual(
            tuple(document.id for document in result),
            ("kpi.average_order_value", "view.paid_orders", "kpi.paid_orders"),
        )

    def test_unmatched_questions_have_no_context(self):
        for question in ("", "?!", "What is our checkout conversion rate?"):
            with self.subTest(question=question):
                self.assertEqual(retrieve(question), ())


if __name__ == "__main__":
    unittest.main()
