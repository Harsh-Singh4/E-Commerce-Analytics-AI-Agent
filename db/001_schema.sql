BEGIN;

CREATE TABLE customers (
    customer_id bigint PRIMARY KEY,
    region text NOT NULL
);

CREATE TABLE products (
    product_id bigint PRIMARY KEY,
    category text NOT NULL
);

CREATE TABLE orders (
    order_id bigint PRIMARY KEY,
    customer_id bigint NOT NULL REFERENCES customers (customer_id),
    status text NOT NULL CHECK (status IN ('pending', 'paid', 'canceled')),
    ordered_at timestamptz NOT NULL,
    paid_at timestamptz,
    CHECK ((status = 'paid') = (paid_at IS NOT NULL))
);

CREATE TABLE order_items (
    line_id bigint PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES orders (order_id),
    product_id bigint NOT NULL REFERENCES products (product_id),
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(12, 2) NOT NULL CHECK (unit_price >= 0)
);

COMMIT;
