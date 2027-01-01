from typing import Literal
import dspy
from workspace.scripts import key_validator

CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]
ALLOWED = {"stay_cost", "daily_food_cost", "transport_cost"}

class TaskClassifierSig(dspy.Signature):
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()

def reward_fn(args, pred) -> float:
    tasks = getattr(pred, "tasks", None) or []
    return 1.0 if any(t in ALLOWED for t in tasks) else 0.0

dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.Refine(module=dspy.Predict(TaskClassifierSig), N=2, reward_fn=reward_fn, threshold=1.0)

pred = clf(last_message="Отель $100 на 2 ночи")
print(pred.tasks)