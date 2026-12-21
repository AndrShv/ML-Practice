from pathlib import Path
import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CSV_DIR = BASE_DIR / "csv"
data = pd.read_csv(CSV_DIR / "trips_250.csv")

with_out_duplicates = data.drop_duplicates(subset=["trip_id"], keep="first")

dropped_columns = ["nights", "hotel_per_night", "ticket_per_person", "food_per_day"]
sorted_trips = with_out_duplicates.dropna(subset=dropped_columns)
validated_trips = sorted_trips[
    (sorted_trips["nights"] > 0) &
    (sorted_trips["people"] > 0) &
    (sorted_trips["hotel_per_night"] >= 0) &
    (sorted_trips["ticket_per_person"] >= 0) &
    (sorted_trips["food_per_day"] >= 0)
    ]

print(validated_trips.head())

