SELECT id, status, created_at FROM orders
WHERE status LIKE '%paid%' AND created_at >= NOW() - INTERVAL '90 days'
ORDER BY created_at DESC LIMIT 20;
