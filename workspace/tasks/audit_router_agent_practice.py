from pathlib import Path
from typing import TypedDict, Annotated, Literal

import numpy as np
import pandas as pd
from langchain_core.messages import BaseMessage
from langchain_core.tools import tool
from langgraph.graph import add_messages
from pydantic import BaseModel, Field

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

MODEL = "google_genai:gemini-3.5-flash-lite"
CostTasks = Literal["stay_cost", "daily_food_cost", "transport_cost"]
status_for_audits = Literal["ok", "quarantine"]



@tool
async def calc_stay_cost(nights: int, price_per_night: float) -> float:
    """Calculate the hotel cost for the given number of nights and price per night."""
    if nights <= 0 or price_per_night < 0:
        raise ValueError("nights must be positive and price_per_night non-negative")
    return round(nights * price_per_night, 2)


@tool
async def calc_transport_cost(people: int, ticket_price_per_person: float, extra_fees: float = 0.0) -> float:
    """Calculate transport cost from passenger count, ticket price, and optional extra fees."""
    if people <= 0 or ticket_price_per_person < 0 or extra_fees < 0:
        raise ValueError("Invalid transport parameters")
    return round(people * ticket_price_per_person + extra_fees, 2)

@tool
async def calc_daily_food(people: int, days: int, daily_per_person: float) -> float:
    """Calculate total food cost for all people across days (+1 buffer day for check-in/out meals)."""
    if people <= 0 or days <= 0 or daily_per_person < 0:
        raise ValueError("Invalid food parameters")
    return round(people * daily_per_person * (days + 1), 2)


class ModelState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    tasks: list[CostTasks]
    trip_id: str
    audit_status: list[status_for_audits]

class MessageClassifier(BaseModel):
    tasks: list[CostTasks] = Field(
        default_factory=list,
        description=(
            "One or more cost calculations requested by the user. "
            "Useа empty list only if no cost calculation is needed."
        ),
    )
    reason: str = Field(..., max_length=300)



TASK_TO_TOOLS: dict[CostTasks, list] = {
    "stay_cost": [calc_stay_cost],
    "transport_cost": [calc_transport_cost],
    "daily_food_cost": [calc_daily_food],
}

