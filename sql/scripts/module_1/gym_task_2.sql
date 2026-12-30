SELECT id, email, country FROM users WHERE country IN ('DE', 'UA')
ORDER BY created_at DESC;