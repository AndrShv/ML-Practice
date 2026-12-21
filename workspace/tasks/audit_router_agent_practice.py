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

multiplier_eu_usa = 1.07

validated_trips["currency"] = validated_trips["currency"].replace(
    {
        "USD": "EUR",
        "N/A": None
    }
)
transferable_columns = ["hotel_per_night", "ticket_per_person", "food_per_day"]
validated_trips[transferable_columns] = validated_trips[transferable_columns] * multiplier_eu_usa

# print(validated_trips[transferable_columns + ["currency"]].head())
RATES = {
    "USD": 1.0,
    "EUR": 1.1
}

validated_trips["rate"] = validated_trips["currency"].map(RATES)
validated_trips["stay_cost_usd"] = (
        validated_trips["nights"] * validated_trips["hotel_per_night"] * validated_trips["rate"]
)
validated_trips["transport_cost_usd"] = (
        validated_trips["people"] * validated_trips["ticket_per_person"] * validated_trips["rate"]
)

validated_trips["food_cost_usd"] = (
        validated_trips["people"]
        * validated_trips["food_per_day"]
        * (validated_trips["nights"] + 1)
        * validated_trips["rate"]
)

validated_trips["total_cost_usd"] = (
        validated_trips["stay_cost_usd"]
        + validated_trips["transport_cost_usd"]
        + validated_trips["food_cost_usd"]
)

grouped_data = (validated_trips.groupby(by="city")["total_cost_usd"]
                .agg(trips="count",
                     mean="mean",
                     median="median",
                     std="std",
                     p90=lambda s: np.percentile(s.to_numpy(), 90),
                     )
                .round(2)
                .sort_values(by="mean", ascending=False)
                )
print(grouped_data.head())
