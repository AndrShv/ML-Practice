SELECT id, category FROM products
WHERE category IN('books', 'audio') AND price BETWEEN 20 AND 150;
