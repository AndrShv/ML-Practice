from typing import Literal
import dspy
from workspace.scripts import key_validator
from workspace.tasks.dspy.dspy_example import (
    calc_daily_food,
    calc_stay_cost,
    calc_transport_cost,
)

CORE_TASK = {
    "stay_cost": calc_stay_cost,
    "transport_cost": calc_transport_cost,
    "daily_food_cost": calc_daily_food,
}
ALLOWED_TASKS = set(CORE_TASK)

CostTask = Literal["stay_cost", "transport_cost", "daily_food_cost"]


class TaskClassifierSig(dspy.Signature):
    """Выбирает категории расходов и кратко считает результат."""
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()
    result: str = dspy.OutputField(desc="Расчёт по выбранным категориям и итог")


def normalize_tasks(pred) -> list[str]:
    raw = getattr(pred, "tasks", None)
    if raw is None:
        return []
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",") if x.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x).strip() for x in raw if str(x).strip()]
    else:
        return []
    return [t for t in dict.fromkeys(items) if t in ALLOWED_TASKS]


def reward_fn(args, pred) -> float:
    tasks = normalize_tasks(pred)
    result = (getattr(pred, "result", "") or "").strip()
    return 1.0 if tasks and result else 0.0


dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.Refine(module=dspy.Predict(TaskClassifierSig), N=2, reward_fn=reward_fn, threshold=1.0)

pred = clf(last_message="Отель $100 на 2 ночи")
tasks = normalize_tasks(pred)
print("tasks:", tasks)
print("result:", pred.result)