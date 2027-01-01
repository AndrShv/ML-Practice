from typing import Literal
import dspy
from workspace.scripts import key_validator

CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]

class TaskClassifierSig(dspy.Signature):
    """Выбирает категории расходов и кратко считает результат."""
    last_message: str = dspy.InputField()
    tasks: list[CostTask] = dspy.OutputField()
    result: str = dspy.OutputField(desc="Расчёт по выбранным категориям и итог")

dspy.configure(lm=dspy.LM("gemini/gemini-3.5-flash-lite", api_key=key_validator.check_key()))
clf = dspy.ChainOfThought(TaskClassifierSig)

pred = clf(last_message="Билеты уже есть, посчитай только еду $35/день и отель $90 на 4 ночи, 2 чел")
print("reasoning:", pred.reasoning)
print("tasks:", pred.tasks)
print("result:", pred.result)