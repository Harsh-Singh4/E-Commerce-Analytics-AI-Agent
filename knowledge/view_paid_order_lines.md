# Paid order lines view

ID: view.paid_order_lines
Aliases: analytics.paid_order_lines | paid order lines | order lines | line items | category | categories | product | products | product_id | line_total | unit_price

Use `analytics.paid_order_lines` to break paid sales down by product or category. There is one row per line item on a paid order. An order with multiple lines appears multiple times.

| Columns | Meaning |
| --- | --- |
| `line_id`, `order_id` | Unique line identifier and its parent order |
| `product_id`, `category` | Product identifier and category |
| `customer_id`, `region` | Buyer identifier and region |
| `paid_at` | Parent order's payment timestamp used for UTC reporting periods |
| `quantity`, `unit_price`, `line_total` | Units sold, price per unit in USD, and quantity times unit price in USD |

Summing `line_total` gives gross paid sales. Use `COUNT(DISTINCT order_id)` to count paid orders that contained at least one matching line.

```sql
SELECT category, SUM(line_total) AS gross_paid_sales
FROM analytics.paid_order_lines
WHERE paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
  AND paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00'
GROUP BY category
ORDER BY category;
```
