# Paid orders view

ID: view.paid_orders
Aliases: analytics.paid_orders | order totals | order_total | order-level view | customer region

Use `analytics.paid_orders` for order value, order counts, and repeat purchases. There is one row per paid order. Order totals include all lines in the basket.

| Column | Meaning |
| --- | --- |
| `order_id` | Unique order identifier |
| `customer_id` | Customer identifier for grouping orders by buyer |
| `region` | Customer region |
| `paid_at` | Payment timestamp used for UTC reporting periods |
| `order_total` | Sum of quantity times unit price across the order's lines in USD |

For category or product breakdowns, use the `analytics.paid_order_lines` view.

```sql
SELECT region, COUNT(*) AS paid_orders
FROM analytics.paid_orders
WHERE paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
  AND paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00'
GROUP BY region
ORDER BY region;
```
