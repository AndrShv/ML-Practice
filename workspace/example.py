from pathlib import Path

import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
import duckdb

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_DIR = BASE_DIR / "csv"
if not CSV_DIR.exists():
    raise FileNotFoundError(f"Файл не найден: {CSV_DIR}")

file_path = CSV_DIR / "trips_250.csv"

csv_file = duckdb.sql(
    f"""SELECT 
        trip_id,
        city,
        SUM(hotel_per_night) AS hotel_sum,
        SUM(ticket_per_person) AS ticket_sum,
        SUM(food_per_day) AS food_sum
        FROM read_csv_auto('{file_path.as_posix()}')
        GROUP BY trip_id, city
        LIMIT 10
        """
)

csv_file.write_csv(str(CSV_DIR / "total_revenue.csv"))
df = csv_file.df()

print(df.head())