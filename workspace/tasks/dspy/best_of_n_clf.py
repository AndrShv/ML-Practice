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
    """Выбирает категории расходов и кратко считает результат."""
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()
    result: str = dspy.OutputField(desc="Расчёт по выбранным категориям и итог")


def reward_fn(args, pred) -> float:
    raw = getattr(pred, "tasks", None) or []
    tasks = [t.strip() for t in raw.split(",")] if isinstance(raw, str) else list(raw)
    result = (getattr(pred, "result", "") or "").strip()
    return 1.0 if any(t in ALLOWED_TASKS for t in tasks) and result else 0.0


dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.BestOfN(module=dspy.ChainOfThought(TaskClassifierSig), N=2, reward_fn=reward_fn, threshold=1.0)

pred = clf(last_message="2 чел, перелёт $250 и еда $40/день на 3 дня")
print("tasks:", pred.tasks)
print("result:", pred.result)