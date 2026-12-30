SELECT
    orders.id,
    orders.status,
    products.sku,
    order_items.quantity,
    order_items.unit_price,
    (order_items.quantity * order_items.unit_price) AS position_sum
FROM orders
INNER JOIN order_items ON order_items.order_id = orders.id
INNER JOIN products ON  order_items.product_id = products.id
LIMIT 30;