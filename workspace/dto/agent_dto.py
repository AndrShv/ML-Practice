from typing import TypedDict, Annotated, Literal

from langgraph.graph import add_messages
from pydantic import BaseModel, Field


class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    message_type: str | None
    next: str | None

class MessageClassifier(BaseModel):
    message_type: Literal["emotional", "logical"] = Field(
        ...,
        description=(
            "Classify if the message requires an emotional (therapist) "
            "or logical response"
        ),
    )
