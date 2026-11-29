-- June 2025 in UTC, based on payment time.
-- Compute one total per paid order before averaging.
WITH order_totals AS (
    SELECT
        orders.order_id,
        COALESCE(SUM(order_items.quantity * order_items.unit_price), 0) AS order_total
    FROM orders
    LEFT JOIN order_items ON order_items.order_id = orders.order_id
    WHERE orders.status = 'paid'
      AND orders.paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
      AND orders.paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00'
    GROUP BY orders.order_id
)
SELECT
    COUNT(*) AS paid_orders,
    ROUND(COALESCE(SUM(order_total), 0), 2) AS gross_paid_sales,
    ROUND(AVG(order_total), 2) AS average_order_value
FROM order_totals;
