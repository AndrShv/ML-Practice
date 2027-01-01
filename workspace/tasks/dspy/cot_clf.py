from typing import Literal
import dspy
from workspace.scripts import key_validator

CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]

class TaskClassifierSig(dspy.Signature):
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()

dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.ChainOfThought(TaskClassifierSig)

pred = clf(last_message="Билеты уже есть, посчитай только еду и отель")
print(pred.reasoning)
print(pred.tasks)