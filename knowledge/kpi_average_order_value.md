# Average order value

ID: kpi.average_order_value
Aliases: AOV | average spend per order | spend per order | average basket value | basket size in dollars | average value of paid orders
Views: view.paid_orders

Divide gross paid sales by paid order count. Use `AVG(order_total)` on `analytics.paid_orders`, where each row is one paid order. This gives the average whole-basket value.

Report overall AOV or group by payment period or customer region. If asked for category AOV, clarify whether the user means average category spend per matching order or the average total basket of orders that contain that category. Use the order's `paid_at` and a half-open UTC window. Report an empty window as unavailable.

```sql
SELECT ROUND(AVG(order_total), 2) AS average_order_value
FROM analytics.paid_orders
WHERE paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
  AND paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00';
```
