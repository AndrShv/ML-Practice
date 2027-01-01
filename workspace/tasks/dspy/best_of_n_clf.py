from typing import Literal
import dspy
from workspace.scripts import key_validator

CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]
ALLOWED = {"stay_cost", "daily_food_cost", "transport_cost"}

class TaskClassifierSig(dspy.Signature):
    """Выбирает категории расходов и кратко считает результат."""
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()
    result: str = dspy.OutputField(desc="Расчёт по выбранным категориям и итог")

def reward_fn(args, pred) -> float:
    tasks = getattr(pred, "tasks", None) or []
    result = (getattr(pred, "result", "") or "").strip()
    return 1.0 if any(t in ALLOWED for t in tasks) and result else 0.0

dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.BestOfN(module=dspy.ChainOfThought(TaskClassifierSig), N=2, reward_fn=reward_fn, threshold=1.0)

pred = clf(last_message="2 чел, перелёт $250 и еда $40/день на 3 дня")
print("tasks:", pred.tasks)
print("result:", pred.result)