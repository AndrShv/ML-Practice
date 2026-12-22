from typing import TypedDict, Annotated, Literal

from langgraph.graph import add_messages
from pydantic import BaseModel, Field


class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    message_type: str | None
    next: str | None

class MessageClassifier(BaseModel):
    message_type: Literal["emotional", "logical", "business"] = Field(
        ...,
        description=(
            "Classify if the message requires an emotional (therapist), "
            "logical or business response"
        ),
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence in choosing the message category (0.0 to 1.0)",
    )
    reason: str = Field(
        ...,
        min_length=1,
        max_length=1024,
        description="A short explanation (1 sentence) why this category is chosen",
    )


class BusinessAdvice(BaseModel):
    action_steps: list[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description=("The certained steps in near future")
    )

    key_risks_in_actions: list[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description=("The major risks, where attention is mostly required")
    )
