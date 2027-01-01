from typing import Literal
import dspy
from workspace.scripts import key_validator

CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]

class TaskClassifierSig(dspy.Signature):
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()

dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.Predict(TaskClassifierSig)

pred = clf(last_message="2 чел, 4 ночи, отель $90, перелёт $250, еда $35/день")
print(pred.tasks)