# Gross paid sales

ID: kpi.gross_paid_sales
Aliases: gross sales | paid sales | sales revenue | gross revenue | sales | revenue
Views: view.paid_orders | view.paid_order_lines

Sum the value of items in paid orders, in USD, before refunds, tax, and shipping. The dataset has no refund, tax, or shipping amounts.

Use `SUM(order_total)` on `analytics.paid_orders` for totals by period or customer region. Use `SUM(line_total)` on `analytics.paid_order_lines` for product or category breakdowns. Both versions use `paid_at` and a UTC window with an inclusive start and exclusive end. For an empty window, total sales are zero.

```sql
SELECT COALESCE(SUM(order_total), 0.00) AS gross_paid_sales
FROM analytics.paid_orders
WHERE paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
  AND paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00';
```
