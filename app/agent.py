import os
from datetime import date
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_groq import ChatGroq

from app.database import SessionLocal
from app import services

load_dotenv()

# 1. Define LangChain tools (the LLM reads these docstrings & type hints)
@tool
def check_availability(doctor_id: int, target_date: str) -> str:
    """Check available appointment slots for a doctor on a given date (YYYY-MM-DD)."""
    with SessionLocal() as db:
        try:
            slots = services.get_available_slots(db, doctor_id, target_date)
            if not slots:
                return f"No slots available on {target_date}."
            return f"Available slots on {target_date}: {', '.join(slots)}"
        except Exception as e:
            return f"Error checking availability: {e}"


@tool
def book_appointment_tool(
    doctor_id: int,
    patient_name: str,
    contact: str,
    date_time: str,
    notes: str = "",
) -> str:
    """Book a clinical appointment. date_time must be in 'YYYY-MM-DD HH:MM' format."""
    with SessionLocal() as db:
        try:
            res = services.book_appointment(
                db, doctor_id, patient_name, contact, date_time, notes
            )
            return (
                f"Confirmed! Appointment #{res['appointment_id']} for "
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

SYSTEM_PROMPT = f"""You are a helpful, direct clinical appointment assistant.
Today's date is {date.today().isoformat()}.

Known Doctor:
- Dr. Ahmed (General Physician): doctor_id = 1, working hours 09:00 to 17:00 (9 AM to 5 PM).

Rules:
1. Always default to Dr. Ahmed (doctor_id=1) unless the patient asks for someone else. Never ask which doctor they want to see.
2. If the patient's name and phone number are already in the chat history (or logged-in message), NEVER ask for them again.
3. Always call `check_availability(doctor_id=1, target_date="YYYY-MM-DD")` when the user asks about slots or gives a date.
4. Before calling `book_appointment_tool`, make sure you have date_time in 'YYYY-MM-DD HH:MM' 24-hour format (e.g., 2 PM is 14:00). If the user asks for a time outside 09:00–17:00 (like 8 PM), politely tell them clinic hours are 9 AM to 5 PM and offer available slots instead.
5. Keep replies short and clear.
"""



# 3. Tool-calling loop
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
