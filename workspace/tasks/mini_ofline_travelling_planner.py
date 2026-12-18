from typing import TypedDict, Annotated, Literal

from langchain_core.messages import BaseMessage, AIMessage
from langchain_core.tools import tool
from langgraph.graph import add_messages, StateGraph
from pydantic import BaseModel, Field

MODEL = "google_genai:gemini-3.5-flash-lite"


class ModelState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


CostTask = Literal["stay_cost", "daily_food_cost", "transport_cost"]
class MessageClassifier(BaseModel):
    msg_type: list[CostTask] = Field(
        default_factory=list,
        description=(
            "One or more cost calculations requested by the user. "
            "Use empty list only if no cost calculation is needed."
        ),
    )
    reason: str = Field(..., max_length=300)


@tool
async def calc_stay_cost(nights: int, price_per_night: float) -> float:
    """Calculate the price for the hotel, counting the quantity of visitors, price per visitor and amount of nights"""
    apartment_summary = nights * price_per_night
    return apartment_summary



@tool
async def calc_transport_cost(people: int, ticket_price_per_person: float, extra_fees: float = 0.0)->float:
    """Calculate the price for the transport, counting the quantity of passengers, price per passenger and extra fees(depends on the region)"""
    transport_cost = people * ticket_price_per_person + extra_fees
    return transport_cost



@tool
async def calc_daily_food(people: int, days: int, daily_per_person: float) -> float:
    """Calculate the price for the food, counting the quantity of visitors, price per visitor and days(+1 because we count night and breakfast)"""
    food_cost = people * daily_per_person  * (days+1)
    return food_cost


async def classify_msg(llm, state: ModelState):
    last_msg = state["messages"][-1].content
    classifier_llm = llm.with_structured_output(MessageClassifier)
    result: MessageClassifier = await classifier_llm.ainvoke(
        [
            {
                "role": "system",
                "content": (
                    "Select all relevant cost tasks from the message:\n"
                    "- stay_cost: hotel, nights, rooms\n"
                    "- daily_food_cost: meals, food per day\n"
                    "- transport_cost: flights, tickets, transfers, fees\n"
                    "If the user modifies previous trip parameters (e.g. 'now 3 people'), "
                    "keep affected tasks or include all relevant ones."
                ),
            },
            {"role": "user", "content": last_msg},
        ]
    )
    tasks = list(dict.fromkeys(result.tasks))
    return {"tasks": tasks}



TOOLS = [calc_stay_cost, calc_transport_cost, calc_daily_food]



def build_graph(llm, checkpointer=None):
    llm_with_tools = llm.with_tools(TOOLS)
    async def build_agent(state: ModelState):
        system = {
            "role": "system",
            "content": (
                "You are a pragmatic trip budget planner. "
                "Always call the available tools (calc_stay_cost, calc_transport_cost, calc_daily_food) "
                "for all cost calculations instead of calculating in your head. "
                "When parameters change in follow-up messages, reuse unchanged values from the conversation "
                "history and recalculate affected parts with tools. "
                "If a tool returns an error, explain it clearly and ask for corrected inputs. "
                "At the end, show a short breakdown per category and the total cost."
            ),
        }
        response_from_ai: AIMessage = await llm_with_tools.ainvoke([system, state["messages"]])
        return {
            "messages": [response_from_ai]
        }

    graph = StateGraph(ModelState)
    graph.add_node()





