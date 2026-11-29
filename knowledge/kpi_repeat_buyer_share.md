# Repeat buyer share

ID: kpi.repeat_buyer_share
Aliases: repeat purchase rate | repeat buyer rate | customers who bought again | bought again | repeat buyers | placed more than one order | bought more than once
Views: view.paid_orders

Within the requested period, divide the number of buyers with at least two paid orders by the number with at least one paid order. A payment before the start of the window does not count toward either group.

Use `analytics.paid_orders` and group the selected rows by `customer_id` before counting buyers. Use the same half-open UTC `paid_at` window for both counts. Report the ratio as a percentage and use unavailable when nobody paid in the period.

```sql
WITH buyer_orders AS (
    SELECT customer_id, COUNT(*) AS paid_order_count
    FROM analytics.paid_orders
    WHERE paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
      AND paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00'
    GROUP BY customer_id
)
SELECT
    COUNT(*) FILTER (WHERE paid_order_count >= 2) AS repeat_buyers,
    COUNT(*) AS buyers,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE paid_order_count >= 2) / NULLIF(COUNT(*), 0),
        2
    ) AS repeat_buyer_pct
FROM buyer_orders;
```
