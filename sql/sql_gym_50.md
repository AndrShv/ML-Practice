# SQL Gym: 50 задач от новичка до Middle

Схема базы:
- `users (id, email, country, created_at)`
- `products (id, sku, category, price, is_active)`
- `orders (id, user_id, status, created_at)`
- `order_items (id, order_id, product_id, quantity, unit_price)`

---

## Блок 1. SELECT, WHERE, DISTINCT, ORDER BY, LIMIT (10 задач)

1. Выведи все колонки всех пользователей (`users`).
```sql 
SELECT * FROM users; 
```
2. Выведи `id`, `email` и `country` всех пользователей из страны `'PL'`.
```sql
SELECT id, email, country FROM users WHERE country IN ('PL');
 ```
3. Выведи `id`, `email` и `country` всех пользователей из `'UA'` или `'DE'`, отсортированных по `created_at` от новых к старым (`DESC`).
```sql
SELECT id, email, country FROM users WHERE country IN ('DE', 'UA')
ORDER BY created_at DESC;
```

4. Выведи уникальные страны (`country`) из таблицы `users` в алфавитном порядке.
```sql
SELECT DISTINCT country FROM users;
```

5. Выведи все активные товары (`is_active = true`) дороже `50`.
```sql
SELECT id, is_active FROM products WHERE is_active = 'true';
 ```

6. Выведи товары из категорий `'books'` или `'audio'`, цена которых находится в диапазоне от `10` до `150` включительно (`BETWEEN`).
```sql
SELECT id, category FROM products
WHERE category IN('books', 'audio') AND price BETWEEN 20 AND 150;
```

7. Выведи первые `5` самых дорогих товаров (учитывая только `id`, `sku`, `category`, `price`).
```sql
SELECT id, sku, category, price FROM products
ORDER BY price DESC
LIMIT 5;
```

8. Выведи товары с `6` по `10` место по цене (пагинация через `LIMIT` и `OFFSET`).
```sql
SELECT id, sku, category, price FROM products
ORDER BY price ASC
LIMIT 5 OFFSET 5;
```

9. Выведи пользователей, чей `email` начинается на `'user1'` (`ILIKE`).
```sql
SELECT email FROM users WHERE email LIKE '%user1%';
```

10. Выведи `id`, `status`, `created_at` всех заказов со статусом `'paid'`, созданных за последние `90` дней (`NOW() - INTERVAL '90 days'`).
```sql
SELECT id, status, created_at FROM orders
WHERE status LIKE '%paid%' AND created_at >= NOW() - INTERVAL '90 days'
ORDER BY created_at DESC LIMIT 20;
```
---

## Блок 2. JOIN — соединение таблиц (10 задач)

11. Выведи `orders.id`, `orders.status` и `users.email` для всех заказов (`INNER JOIN`).
12. Выведи `orders.id`, `users.email` и `users.country` только для заказов со статусом `'shipped'`.
13. Выведи `orders.id`, `order_items.product_id`, `order_items.quantity` и `order_items.unit_price` для всех позиций заказов.
14. Выведи `orders.id`, `products.sku`, `products.category`, `order_items.quantity` и `order_items.unit_price` (три таблицы: `orders` -> `order_items` -> `products`).
15. Выведи `orders.id`, `products.sku`, `order_items.quantity`, `order_items.unit_price` и вычисляемую колонку `position_sum = quantity * unit_price` для первых `30` строк.
16. Выведи **всех** пользователей (`users.id`, `users.email`) и `orders.id` их заказов, включая тех, у кого заказов нет (`LEFT JOIN`).
17. Найди пользователей, у которых **нет ни одного заказа** (`LEFT JOIN` + `WHERE orders.id IS NULL`).
18. Найди товары (`products.id`, `products.sku`), которые **ни разу не заказывали** (`LEFT JOIN` к `order_items`).
19. Выведи `users.email`, `orders.id`, `products.sku`, `order_items.quantity` для всех заказов пользователей из `'PL'` (четыре таблицы).
20. Найди заказы со статусом `'paid'`, в которых был заказан хотя бы один **неактивный** товар (`products.is_active = false`).

---

## Блок 3. GROUP BY, HAVING и агрегации (10 задач)

21. Посчитай общее количество пользователей в таблице `users`.
22. Посчитай количество пользователей в каждой стране (`country`), отсортируй от большей к меньшей.
23. Посчитай количество товаров, минимальную, среднюю и максимальную цену в каждой категории (`products.category`).
24. Посчитай количество заказов по каждому статусу (`orders.status`).
25. Посчитай общую выручку (`SUM(order_items.quantity * order_items.unit_price)`) по всем позициям в `order_items`.
26. Посчитай выручку по каждому заказу (`orders.id`), отсортируй от самого дорогого заказа к самому дешёвому.
27. Посчитай количество заказов и общую выручку по каждому пользователю **только для статусов `'paid'` и `'shipped'`**.
28. Из задачи 27 оставь только пользователей с общей выручкой больше `500` (`HAVING`).
29. Посчитай выручку по каждой категории товаров (`products.category`) среди оплаченных заказов (`'paid'`). Оставь категории с выручкой больше `1000`.
30. Посчитай помесячную выручку и количество уникальных оплаченных заказов (`COUNT(DISTINCT orders.id)`) за последние `6` месяцев (`DATE_TRUNC('month', orders.created_at)`).

---

## Блок 4. CTE (`WITH`) и оконные функции (10 задач)

31. С помощью `WITH` сначала посчитай сумму каждого заказа (`order_totals`), а затем выведи средний чек по всему магазину.
32. Используя `order_totals` из задачи 31, выведи средний чек по каждой стране (`users.country`).
33. Выведи все товары и пронумеруй их по убыванию цены внутри каждой категории (`ROW_NUMBER() OVER (PARTITION BY category ORDER BY price DESC)`).
34. Повтори задачу 33, но используй `DENSE_RANK()` и оставь только топ-3 товара в каждой категории.
35. Для каждого заказа выведи `orders.id`, `orders.user_id`, `orders.created_at` и порядковый номер этого заказа у конкретного пользователя.
36. Для каждого заказа выведи дату предыдущего заказа этого же пользователя (`LAG(orders.created_at)`).
37. Для каждого пользователя найди дату его первого заказа и посчитай, сколько дней прошло от регистрации (`users.created_at`) до первого заказа.
38. Посчитай дневную выручку для заказов `'paid'` и добавь накопительную выручку с начала периода (`SUM(daily_revenue) OVER (ORDER BY day)`).
39. Для дневной выручки (задача 38) добавь колонку с выручкой предыдущего дня (`LAG()`) и разницей между текущим и предыдущим днём.
40. Для каждого товара посчитай его долю (в %) в общей выручке своей категории (`SUM(...) OVER (PARTITION BY category)`).

---

## Блок 5. Комбинированные задачи уровня Middle (10 задач)

41. **LTV пользователей:** выведи `users.id`, `users.email`, `users.country`, количество оплаченных заказов, общую сумму покупок и средний чек. Включи пользователей без заказов (с нулями через `COALESCE`).
42. **Отток (Churn):** найди пользователей, которые делали заказы раньше, но не делали ни одного заказа за последние `60` дней.
43. **Повторные покупки:** посчитай, какой процент пользователей сделал `>= 2` оплаченных заказов.
44. **Корзина:** найди пары товаров (`product_a`, `product_b`), которые чаще всего встречаются вместе в одном заказе (`self-join` на `order_items`).
45. **Аномальные заказы:** найди заказы со статусом `'paid'`, сумма которых больше среднего чека по стране покупателя минимум в `2` раза.
46. **Сравнение категорий:** для каждой страны найди самую популярную категорию товаров по выручке (через `WITH` + `ROW_NUMBER()`).
47. **Оперативное обновление (Upsert):** напиши `INSERT INTO products ... ON CONFLICT (id) DO UPDATE`, чтобы безопасно обновлять цену и статус товара.
48. **Безопасное удаление:** удали из `orders` все заказы со статусом `'cancelled'` старше `120` дней, предварительно проверив их через `SELECT`.
49. **Календарь без пропусков:** сгенерируй ряд дат за последние `30` дней (`generate_series`) и приклей к нему дневную выручку, чтобы дни без продаж отображались как `0`.
50. **Оптимизация:** возьми запрос из задачи 45, оберни его в `EXPLAIN (ANALYZE, BUFFERS)`, найди узкие места (`Seq Scan` / сортировки) и запиши выводы.