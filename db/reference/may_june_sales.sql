BEGIN READ ONLY;

WITH order_totals AS (
    SELECT
        orders.order_id,
        orders.paid_at,
        COALESCE(SUM(items.quantity * items.unit_price), 0) AS order_total
    FROM public.orders
    LEFT JOIN public.order_items AS items USING (order_id)
    WHERE orders.status = 'paid'
      AND orders.paid_at >= TIMESTAMPTZ '2025-05-01 00:00:00+00'
      AND orders.paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00'
    GROUP BY orders.order_id
)
SELECT
    TO_CHAR(paid_at AT TIME ZONE 'UTC', 'YYYY-MM') AS month,
    COUNT(*) AS paid_orders,
    SUM(order_total) AS gross_paid_sales,
    ROUND(AVG(order_total), 2) AS average_order_value
FROM order_totals
GROUP BY month
ORDER BY month;

WITH category_totals AS (
    SELECT
        products.category,
        SUM(items.quantity * items.unit_price) FILTER (
            WHERE orders.paid_at < TIMESTAMPTZ '2025-06-01 00:00:00+00'
        ) AS may_sales,
        SUM(items.quantity * items.unit_price) FILTER (
            WHERE orders.paid_at >= TIMESTAMPTZ '2025-06-01 00:00:00+00'
        ) AS june_sales
    FROM public.orders
    JOIN public.order_items AS items USING (order_id)
    JOIN public.products USING (product_id)
    WHERE orders.status = 'paid'
      AND orders.paid_at >= TIMESTAMPTZ '2025-05-01 00:00:00+00'
      AND orders.paid_at < TIMESTAMPTZ '2025-07-01 00:00:00+00'
    GROUP BY products.category
)
SELECT category, may_sales, june_sales, june_sales - may_sales AS sales_change
FROM category_totals
ORDER BY sales_change DESC, category;

COMMIT;
