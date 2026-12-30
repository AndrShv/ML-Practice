# SQL Cheatsheet: от базы до уровня Middle

Все примеры ниже привязаны к твоей схеме — без сокращённых алиасов вроде `o`, `oi`, `p`, `u`, чтобы сразу было видно, откуда берётся каждое поле:
- `users (id, email, country, created_at)`
- `products (id, sku, category, price, is_active)`
- `orders (id, user_id, status, created_at)`
- `order_items (id, order_id, product_id, quantity, unit_price)`

---

## 1. Порядок написания vs реальный порядок выполнения

Мы **пишем** запрос в одном порядке, а база **выполняет** его в другом:

| Порядок выполнения | Оператор | Зачем нужен |
| :--- | :--- | :--- |
| 1 | `FROM` / `JOIN` | Выбрать таблицы и соединить их между собой |
| 2 | `WHERE` | Отфильтровать **отдельные строки** до группировки |
| 3 | `GROUP BY` | Сгруппировать строки по указанным полям |
| 4 | `HAVING` | Отфильтровать **готовые группы** (после агрегации) |
| 5 | `SELECT` | Выбрать нужные колонки, посчитать выражения и оконные функции |
| 6 | `DISTINCT` | Убрать дубликаты строк |
| 7 | `ORDER BY` | Отсортировать итоговый результат |
| 8 | `LIMIT` / `OFFSET` | Ограничить количество возвращаемых строк |

> Именно поэтому в `WHERE` нельзя использовать алиасы из `SELECT` и агрегатные функции (`SUM`, `COUNT`), а в `HAVING` — можно.

---

## 2. Базовая выборка и фильтрация (`SELECT`, `WHERE`, `DISTINCT`)

- `SELECT` — определяет, какие колонки и вычисляемые поля попадут в ответ.
- `WHERE` — отсеивает лишние строки.
- `DISTINCT` — оставляет только уникальные значения.

```sql
SELECT DISTINCT country
FROM users
WHERE created_at >= NOW() - INTERVAL '180 days';
```

Полезные операторы в `WHERE`:
- `IN ('UA', 'PL')` — значение входит в список.
- `BETWEEN 10 AND 100` — диапазон (включительно).
- `ILIKE '%@example%'` — поиск по шаблону без учёта регистра (PostgreSQL).
- `IS NULL` / `IS NOT NULL` — проверка на `NULL` (через `= NULL` в SQL проверять нельзя).

---

## 3. Соединение таблиц (`JOIN`)

Нужны, чтобы собрать данные из нескольких связанных таблиц по внешним ключам (`FK`).

- **`INNER JOIN`** (или просто `JOIN`) — возвращает только те строки, для которых нашлась пара в **обеих** таблицах.
- **`LEFT JOIN`** — возвращает **все** строки из левой таблицы и совпадения из правой (если совпадений нет, справа будут `NULL`). Удобно для поиска «отсутствующих» записей.
- **`RIGHT JOIN`** — зеркально к `LEFT JOIN` (на практике почти не используется, проще поменять таблицы местами).
- **`FULL OUTER JOIN`** — возвращает все строки из обеих таблиц.

```sql
-- Пример INNER JOIN: состав заказов
SELECT
    orders.id AS order_id,
    products.sku,
    order_items.quantity,
    order_items.unit_price,
    (order_items.quantity * order_items.unit_price) AS line_total
FROM orders
INNER JOIN order_items ON order_items.order_id = orders.id
INNER JOIN products ON products.id = order_items.product_id
WHERE orders.status = 'paid';
```

```sql
-- Пример LEFT JOIN: пользователи БЕЗ заказов
SELECT
    users.id,
    users.email
FROM users
LEFT JOIN orders ON orders.user_id = users.id
WHERE orders.id IS NULL;
```

---

## 4. Группировка и фильтрация групп (`GROUP BY`, `HAVING`)

- **`GROUP BY`** — схлопывает множество строк с одинаковым значением ключа в одну строку. Используется вместе с агрегатными функциями: `COUNT()`, `SUM()`, `AVG()`, `MIN()`, `MAX()`.
- **`HAVING`** — фильтр, который применяется **уже после** `GROUP BY`.

> **Правило:** всё, что указано в `SELECT` и не обёрнуто в агрегатную функцию, должно быть в `GROUP BY`.

```sql
SELECT
    orders.user_id,
    COUNT(DISTINCT orders.id) AS orders_count,
    SUM(order_items.quantity * order_items.unit_price) AS total_spent
FROM orders
JOIN order_items ON order_items.order_id = orders.id
WHERE orders.status IN ('paid', 'shipped')
GROUP BY orders.user_id
HAVING SUM(order_items.quantity * order_items.unit_price) > 500;
```

---

## 5. Сортировка и ограничение (`ORDER BY`, `LIMIT`, `OFFSET`)

- **`ORDER BY`** — сортирует результат (`ASC` — по возрастанию, по умолчанию; `DESC` — по убыванию).
- **`LIMIT`** — сколько строк вернуть.
- **`OFFSET`** — сколько строк пропустить (используется для пагинации).

```sql
SELECT
    id,
    sku,
    price
FROM products
WHERE is_active = true
ORDER BY price DESC, id ASC
LIMIT 10 OFFSET 0;
```

---

## 6. CTE (`WITH`) — читаемые подзапросы

`WITH` позволяет разбить сложный запрос на именованные логические шаги внутри одного запроса.

```sql
WITH order_totals AS (
    SELECT
        orders.id AS order_id,
        orders.user_id,
        SUM(order_items.quantity * order_items.unit_price) AS total_amount
    FROM orders
    JOIN order_items ON order_items.order_id = orders.id
    WHERE orders.status = 'paid'
    GROUP BY orders.id, orders.user_id
)
SELECT
    users.country,
    AVG(order_totals.total_amount) AS avg_check
FROM order_totals
JOIN users ON users.id = order_totals.user_id
GROUP BY users.country
ORDER BY avg_check DESC;
```

---

## 7. Оконные функции (`OVER`) — must-have для Middle

В отличие от `GROUP BY`, оконные функции **не схлопывают строки**, а считают значение по «окну» (группе строк) и дописывают его к каждой строке.

Основные функции:
- `ROW_NUMBER()` — уникальная нумерация (1, 2, 3...).
- `RANK()` — рейтинг с пропусками при ничьей (1, 1, 3...).
- `DENSE_RANK()` — рейтинг без пропусков (1, 1, 2...).
- `LAG(column)` / `LEAD(column)` — значение из предыдущей / следующей строки.
- `SUM(column) OVER (...)` — накопительный итог.

```sql
-- Топ-3 самых дорогих товара в каждой категории
WITH ranked_products AS (
    SELECT
        category,
        sku,
        price,
        DENSE_RANK() OVER (PARTITION BY category ORDER BY price DESC) AS category_rank
    FROM products
)
SELECT
    category,
    sku,
    price,
    category_rank
FROM ranked_products
WHERE category_rank <= 3;
```

---

## 8. Модификация данных (`INSERT`, `UPDATE`, `DELETE`)

```sql
-- Вставка с защитой от дубликата по PK (upsert)
INSERT INTO users (id, email, country, created_at)
VALUES (999, 'new@example.dev', 'PL', NOW())
ON CONFLICT (id) DO UPDATE
SET email = EXCLUDED.email;

-- Обновление (ВСЕГДА проверяй WHERE)
UPDATE products
SET is_active = false
WHERE category = 'audio' AND price > 200;

-- Удаление
DELETE FROM orders
WHERE status = 'cancelled';
```

---

## 9. Как смотреть, почему запрос тормозит (`EXPLAIN`)

Добавь перед любым `SELECT` команду `EXPLAIN (ANALYZE, BUFFERS)`:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT *
FROM orders
WHERE user_id = 10;
```

На что смотреть:
- **`Seq Scan`** — полное сканирование всей таблицы (норм для маленьких таблиц, плохо для миллионов строк).
- **`Index Scan` / `Bitmap Index Scan`** — используется индекс.
- **`actual time` и `rows`** — реальное время и количество обработанных строк.