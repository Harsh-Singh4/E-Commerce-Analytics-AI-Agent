-- Fixed IDs make the fixture repeatable without replacing existing rows.
BEGIN;

INSERT INTO customers (customer_id, region)
VALUES (1, 'North'), (2, 'South')
ON CONFLICT (customer_id) DO NOTHING;

INSERT INTO products (product_id, category)
VALUES (1, 'Home'), (2, 'Accessories')
ON CONFLICT (product_id) DO NOTHING;

INSERT INTO orders (order_id, customer_id, status, ordered_at, paid_at)
VALUES
    (101, 1, 'paid', '2025-06-01 00:00:00+00', '2025-06-01 00:00:00+00'),
    (102, 2, 'paid', '2025-06-19 10:00:00+00', '2025-06-19 10:05:00+00'),
    (103, 2, 'canceled', '2025-06-25 12:00:00+00', NULL),
    (104, 1, 'paid', '2025-07-01 00:00:00+00', '2025-07-01 00:00:00+00')
ON CONFLICT (order_id) DO NOTHING;

INSERT INTO order_items (line_id, order_id, product_id, quantity, unit_price)
VALUES
    (1, 101, 1, 1, 60.00),
    (2, 101, 2, 2, 20.00),
    (3, 102, 1, 1, 50.00),
    (4, 103, 2, 1, 200.00),
    (5, 104, 1, 1, 300.00)
ON CONFLICT (line_id) DO NOTHING;

COMMIT;
