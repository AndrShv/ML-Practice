from __future__ import annotations

import argparse
import os
import random
import types
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Union, get_args, get_origin

import psycopg
from pydantic import BaseModel, Field


class UserDTO(BaseModel):
    id: int
    email: str
    country: str
    created_at: datetime


class ProductDTO(BaseModel):
    id: int
    sku: str
    category: str
    price: Decimal
    is_active: bool = True


class OrderDTO(BaseModel):
    id: int
    user_id: int = Field(json_schema_extra={"fk": "users.id"})
    status: str
    created_at: datetime


class OrderItemDTO(BaseModel):
    id: int
    order_id: int = Field(json_schema_extra={"fk": "orders.id"})
    product_id: int = Field(json_schema_extra={"fk": "products.id"})
    quantity: int
    unit_price: Decimal


def unwrap_optional(annotation: Any) -> tuple[Any, bool]:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        args = get_args(annotation)
        non_none = [a for a in args if a is not type(None)]
        is_nullable = type(None) in args
        if len(non_none) == 1:
            return non_none[0], is_nullable
    return annotation, False


def py_type_to_pg(annotation: Any) -> tuple[str, bool]:
    base_type, is_nullable = unwrap_optional(annotation)
    mapping: dict[Any, str] = {
        int: "BIGINT",
        str: "TEXT",
        bool: "BOOLEAN",
        Decimal: "NUMERIC(12, 2)",
        datetime: "TIMESTAMPTZ",
    }
    return mapping.get(base_type, "TEXT"), is_nullable


def build_ddl(table_name: str, model: type[BaseModel]) -> str:
    lines: list[str] = []
    fk_clauses: list[str] = []

    for field_name, field_info in model.model_fields.items():
        pg_type, is_nullable = py_type_to_pg(field_info.annotation)
        col_def = f"    {field_name} {pg_type}"
        if field_name == "id":
            col_def += " PRIMARY KEY"
        elif not is_nullable:
            col_def += " NOT NULL"
        lines.append(col_def)

        extra = field_info.json_schema_extra or {}
        if isinstance(extra, dict) and "fk" in extra:
            target = str(extra["fk"])
            target_table, target_col = target.split(".", 1)
            fk_clauses.append(
                f"    CONSTRAINT fk_{table_name}_{field_name} "
                f"FOREIGN KEY ({field_name}) REFERENCES {target_table}({target_col}) ON DELETE CASCADE"
            )

    all_defs = lines + fk_clauses
    ddl = f"CREATE TABLE IF NOT EXISTS {table_name} (\n" + ",\n".join(all_defs) + "\n);"

    indexes = [
        f"CREATE INDEX IF NOT EXISTS idx_{table_name}_{f} ON {table_name} ({f});"
        for f, info in model.model_fields.items()
        if isinstance(info.json_schema_extra, dict) and "fk" in info.json_schema_extra
    ]
    return "\n".join([ddl, *indexes])


def generate_seed_data(rng: random.Random) -> dict[str, list[dict[str, Any]]]:
    now = datetime.now(timezone.utc)
    countries = ["PL", "UA", "DE", "NL", "US"]
    categories = ["books", "hardware", "cloud", "audio"]
    statuses = ["paid", "shipped", "cancelled", "pending"]

    users = [
        UserDTO(
            id=i,
            email=f"user{i}@example.dev",
            country=rng.choice(countries),
            created_at=now - timedelta(days=rng.randint(10, 365)),
        ).model_dump()
        for i in range(1, 51)
    ]

    products = [
        ProductDTO(
            id=i,
            sku=f"SKU-{1000 + i}",
            category=rng.choice(categories),
            price=Decimal(str(rng.choice([9.99, 19.50, 49.00, 129.99, 299.00]))),
            is_active=rng.random() > 0.1,
        ).model_dump()
        for i in range(1, 21)
    ]

    orders: list[dict[str, Any]] = []
    order_items: list[dict[str, Any]] = []
    item_id = 1

    for order_id in range(1, 201):
        user_id = rng.randint(1, 50)
        status = rng.choices(statuses, weights=[0.55, 0.25, 0.1, 0.1])[0]
        created_at = now - timedelta(days=rng.randint(0, 180), hours=rng.randint(0, 23))
        orders.append(
            OrderDTO(
                id=order_id,
                user_id=user_id,
                status=status,
                created_at=created_at,
            ).model_dump()
        )

        for _ in range(rng.randint(1, 4)):
            product = rng.choice(products)
            qty = rng.randint(1, 3)
            order_items.append(
                OrderItemDTO(
                    id=item_id,
                    order_id=order_id,
                    product_id=product["id"],
                    quantity=qty,
                    unit_price=product["price"],
                ).model_dump()
            )
            item_id += 1

    return {
        "users": users,
        "products": products,
        "orders": orders,
        "order_items": order_items,
    }


def insert_rows(conn: psycopg.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    placeholders = ", ".join(["%s"] * len(cols))
    col_sql = ", ".join(cols)
    sql = f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders}) ON CONFLICT (id) DO NOTHING;"
    values = [tuple(row[c] for c in cols) for row in rows]
    with conn.cursor() as cur:
        cur.executemany(sql, values)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Init and seed SQL gym tables")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Truncate tables and restart identities before seeding",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dsn = os.getenv(
        "DATABASE_URL",
        "postgresql://root:1111@localhost:5432/sql_example",
    )
    schema: list[tuple[str, type[BaseModel]]] = [
        ("users", UserDTO),
        ("products", ProductDTO),
        ("orders", OrderDTO),
        ("order_items", OrderItemDTO),
    ]

    rng = random.Random(42)
    seed = generate_seed_data(rng)

    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                for table_name, model in schema:
                    cur.execute(build_ddl(table_name, model))

                if args.reset:
                    table_names = ", ".join(name for name, _ in reversed(schema))
                    cur.execute(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE;")

            for table_name, _ in schema:
                insert_rows(conn, table_name, seed[table_name])

        with conn.cursor() as cur:
            counts = {}
            for table_name, _ in schema:
                cur.execute(f"SELECT count(*) FROM {table_name};")
                counts[table_name] = cur.fetchone()[0]

    print("Done:", counts)


if __name__ == "__main__":
    main()