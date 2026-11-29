# Paid order count

ID: kpi.paid_orders
Aliases: paid order volume | order volume | paid transactions | number of paid orders | number of orders | how many orders | paid orders | order count
Views: view.paid_orders | view.paid_order_lines

Count each paid order once. This excludes pending and canceled orders.

Use `COUNT(*)` on `analytics.paid_orders` overall or by customer region or period. To count orders containing a product or category, use `COUNT(DISTINCT order_id)` on `analytics.paid_order_lines`. One order can count toward multiple categories, so category counts can overlap. Filter `paid_at` using an inclusive start and exclusive end in UTC.

```sql
SELECT COUNT(*) AS paid_orders
FROM analytics.paid_orders
WHERE paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
  AND paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00';
```
