from typing import Literal
import dspy
from workspace.scripts import key_validator
from workspace.tasks.dspy.dspy_example import (
    calc_daily_food,
    calc_stay_cost,
    calc_transport_cost,
)

CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]
CORE_TASK = {
    "stay_cost": calc_stay_cost,
    "transport_cost": calc_transport_cost,
    "daily_food_cost": calc_daily_food,
}
ALLOWED_TASKS = set(CORE_TASK)

class TaskClassifierSig(dspy.Signature):
    """Выбирает категории расходов и считает результат через инструменты."""
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()
    result: str = dspy.OutputField(desc="Точный расчёт с использованием инструментов")


def calc_stay_cost(nights: int, price_per_night: float) -> float:
    """Стоимость отеля: nights * price_per_night."""
    return round(nights * price_per_night, 2)

def calc_transport_cost(people: int, ticket_price: float) -> float:
    """Стоимость перелёта: people * ticket_price."""
    return round(people * ticket_price, 2)

dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.ReAct(TaskClassifierSig, tools=[calc_stay_cost, calc_transport_cost], max_iters=3)

pred = clf(last_message="2 чел, перелёт $250, отель $90 на 4 ночи")
print("tasks:", pred.tasks)
print("result:", pred.result)