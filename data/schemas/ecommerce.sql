-- E-commerce sample schema (SQLite / Postgres compatible)

CREATE TABLE customers (
    customer_id   INTEGER PRIMARY KEY,
    first_name    TEXT NOT NULL,
    last_name     TEXT NOT NULL,
    email         TEXT UNIQUE NOT NULL,
    city          TEXT,
    country       TEXT,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE products (
    product_id    INTEGER PRIMARY KEY,
    product_name  TEXT NOT NULL,
    category      TEXT NOT NULL,
    price         DECIMAL(10, 2) NOT NULL,
    stock_qty     INTEGER NOT NULL DEFAULT 0,
    is_active     BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE orders (
    order_id      INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers(customer_id),
    order_date    DATE NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('pending', 'shipped', 'delivered', 'cancelled')),
    total_amount  DECIMAL(12, 2) NOT NULL
);

CREATE TABLE order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL REFERENCES orders(order_id),
    product_id    INTEGER NOT NULL REFERENCES products(product_id),
    quantity      INTEGER NOT NULL,
    unit_price    DECIMAL(10, 2) NOT NULL
);

CREATE TABLE payments (
    payment_id    INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL REFERENCES orders(order_id),
    payment_date  TIMESTAMP NOT NULL,
    method        TEXT NOT NULL CHECK (method IN ('card', 'upi', 'cash', 'wallet')),
    amount        DECIMAL(12, 2) NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('success', 'failed', 'refunded'))
);

/*
Relationships:
- customers 1---* orders
- orders 1---* order_items
- products 1---* order_items
- orders 1---* payments

Common metrics:
- revenue = SUM(order_items.quantity * order_items.unit_price)
- order status values: pending, shipped, delivered, cancelled
*/
