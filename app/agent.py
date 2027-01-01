import os
from datetime import date
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_groq import ChatGroq

from app.database import SessionLocal
from app import services

load_dotenv()

DOCTOR_ID = 1


# 1. Define LangChain tools (Dr. Ahmed only)
@tool
def check_availability(target_date: str) -> str:
    """Check available appointment slots with Dr. Ahmed on a given date (YYYY-MM-DD)."""
    with SessionLocal() as db:
        try:
            slots = services.get_available_slots(db, DOCTOR_ID, target_date)
            if not slots:
                return f"No slots available on {target_date}."
            return f"Available slots on {target_date}: {', '.join(slots)}"
        except Exception as e:
            return f"Error checking availability: {e}"


@tool
def book_appointment_tool(
    patient_name: str,
    contact: str,
    date_time: str,
    notes: str = "",
) -> str:
    """Book an appointment with Dr. Ahmed. date_time must be in 'YYYY-MM-DD HH:MM' format."""
    with SessionLocal() as db:
        try:
            res = services.book_appointment(
                db, DOCTOR_ID, patient_name, contact, date_time, notes
            )
            return (
                f"Confirmed! Appointment #{res['appointment_id']} with Dr. Ahmed for "
                f"{res['patient']} at {res['time']}."
            )
        except Exception as e:
            return f"Booking failed: {e}"


@tool
def reschedule_appointment_tool(appointment_id: int, new_date_time: str) -> str:
    """Reschedule an existing appointment by ID to a new 'YYYY-MM-DD HH:MM' time."""
    with SessionLocal() as db:
        try:
            res = services.reschedule_appointment(db, appointment_id, new_date_time)
            return (
                f"Rescheduled! Appointment #{res['appointment_id']} is now at {res['new_time']}."
            )
        except Exception as e:
            return f"Rescheduling failed: {e}"


TOOLS = [check_availability, book_appointment_tool, reschedule_appointment_tool]
TOOL_MAP = {t.name: t for t in TOOLS}

# 2. Initialize Groq LLM and bind tools
llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.0,
    api_key=os.getenv("GROQ_API_KEY"),
    max_retries=2,
)
llm_with_tools = llm.bind_tools(TOOLS)

SYSTEM_PROMPT = f"""You are the booking assistant for Dr. Ahmed's clinic (the only doctor at this clinic).
Today's date is {date.today().isoformat()}.
Clinic hours are 09:00 to 17:00 (9 AM to 5 PM).

Rules:
1. NEVER ask which doctor or specialty the patient wants—Dr. Ahmed is the only doctor here.
2. NEVER ask for the patient's name or phone number if they are already in the chat history (or logged-in message).
3. Always call `check_availability(target_date="YYYY-MM-DD")` when the user asks about slots or gives a date.
4. Before calling `book_appointment_tool`, make sure `date_time` is in 'YYYY-MM-DD HH:MM' 24-hour format (e.g., 2 PM is 14:00). If the user asks for a time outside 09:00–17:00 (like 8 PM), politely tell them clinic hours are 9 AM to 5 PM and offer available slots instead.
5. Keep replies short and clear.
"""


# 3. Multi-turn tool-calling loop
def run_booking_agent(
    user_message: str,
    chat_history: list | None = None,
) -> tuple[str, list]:
    history = list(chat_history) if chat_history else []
    messages = [SystemMessage(content=SYSTEM_PROMPT)] + history
    new_user_msg = HumanMessage(content=user_message)
    messages.append(new_user_msg)
    history.append(new_user_msg)

    for _ in range(5):
        ai_msg = llm_with_tools.invoke(messages)
        messages.append(ai_msg)
        history.append(ai_msg)

        if not ai_msg.tool_calls:
            return ai_msg.content, history

        for tc in ai_msg.tool_calls:
            tool_fn = TOOL_MAP.get(tc["name"])
            if not tool_fn:
                result = f"Unknown tool: {tc['name']}"
            else:
                result = tool_fn.invoke(tc["args"])

            tool_msg = ToolMessage(content=str(result), tool_call_id=tc["id"])
            messages.append(tool_msg)
            history.append(tool_msg)

    fallback = "Sorry, I hit a limit processing that request. Please try again."
    history.append(AIMessage(content=fallback))
    return fallback, history
