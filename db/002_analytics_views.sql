BEGIN;

CREATE SCHEMA IF NOT EXISTS analytics;

CREATE OR REPLACE VIEW analytics.paid_orders AS
SELECT
    orders.order_id,
    orders.customer_id,
    customers.region,
    orders.paid_at,
    COALESCE(SUM(items.quantity * items.unit_price), 0::numeric) AS order_total
FROM public.orders AS orders
JOIN public.customers AS customers ON customers.customer_id = orders.customer_id
LEFT JOIN public.order_items AS items ON items.order_id = orders.order_id
WHERE orders.status = 'paid'
GROUP BY orders.order_id, orders.customer_id, customers.region, orders.paid_at;

CREATE OR REPLACE VIEW analytics.paid_order_lines AS
SELECT
    items.line_id,
    items.order_id,
    items.product_id,
    products.category,
    orders.customer_id,
    customers.region,
    orders.paid_at,
    items.quantity,
    items.unit_price,
    items.quantity * items.unit_price AS line_total
FROM public.order_items AS items
JOIN public.orders AS orders ON orders.order_id = items.order_id
JOIN public.customers AS customers ON customers.customer_id = orders.customer_id
JOIN public.products AS products ON products.product_id = items.product_id
WHERE orders.status = 'paid';

COMMIT;
