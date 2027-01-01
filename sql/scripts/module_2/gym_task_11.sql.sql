SELECT orders.id, orders.status, users.email FROM orders
INNER JOIN users ON users.id = orders.user_id;
