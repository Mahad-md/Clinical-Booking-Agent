from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agent import run_booking_agent
from app.database import SessionLocal, engine, get_db
from app.models import Appointment, Base, Doctor
from app.reminders import check_and_send_reminders
from app import services

scheduler = BackgroundScheduler()


def seed_default_doctor():
    with SessionLocal() as db:
        if db.query(Doctor).count() == 0:
            db.add(
                Doctor(
                    name="Dr. Ahmed",
                    specialty="General Physician",
                    working_hours_start=9,
                    working_hours_end=17,
                    slot_duration_minutes=30,
                )
            )
            db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    seed_default_doctor()

    scheduler.add_job(check_and_send_reminders, "interval", minutes=15)
    scheduler.start()

    print("\n--- Clinical Booking Agent Ready ---")
    print("Patient Chat:  http://127.0.0.1:8000/")
    print("Doctor Portal: http://127.0.0.1:8000/doctor")
    print("API Docs:      http://127.0.0.1:8000/docs\n")

    yield
    scheduler.shutdown()
   


app = FastAPI(title="Clinical Booking Agent API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Pydantic Schemas ---
class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    reply: str


class StatusUpdate(BaseModel):
    status: str  # booked, rescheduled, cancelled, completed


# --- Patient Chat Endpoint ---
@app.post("/chat", response_model=ChatResponse)
def chat_with_agent(payload: ChatRequest):
    history = SESSION_STORE.get(payload.session_id, [])

    user_msg = payload.message
    if not history and payload.patient_name and payload.patient_phone:
        user_msg = (
            f"[Patient logged in: Name={payload.patient_name}, "
            f"Phone={payload.patient_phone}]\n{payload.message}"
        )

    reply, updated_history = run_booking_agent(user_msg, chat_history=history)
    SESSION_STORE[payload.session_id] = updated_history[-MAX_HISTORY_MESSAGES:]
    return ChatResponse(reply=reply, session_id=payload.session_id)

SESSION_STORE: dict[str, list] = {}
MAX_HISTORY_MESSAGES = 20


# --- Doctor Portal Endpoints ---
@app.get("/doctor/appointments")
def list_doctor_appointments(
    doctor_id: int = Query(1),
    date: Optional[str] = Query(None, description="Filter by YYYY-MM-DD"),
    db: Session = Depends(get_db),
):
    query = db.query(Appointment).filter(Appointment.doctor_id == doctor_id)

    if date:
        target = datetime.strptime(date, "%Y-%m-%d")
        query = query.filter(
            Appointment.appointment_time >= target,
            Appointment.appointment_time < target.replace(hour=23, minute=59, second=59),
        )

    appointments = query.order_by(Appointment.appointment_time.asc()).all()
    return [
        {
            "id": a.id,
            "patient_name": a.patient.name,
            "contact": a.patient.contact,
            "time": a.appointment_time.strftime("%Y-%m-%d %H:%M"),
            "status": a.status,
            "notes": a.notes,
            "reminder_sent": a.reminder_sent,
        }
        for a in appointments
    ]


@app.patch("/doctor/appointments/{appointment_id}/status")
def update_appointment_status(
    appointment_id: int,
    payload: StatusUpdate,
    db: Session = Depends(get_db),
):
    appt = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found")

    appt.status = payload.status
    db.commit()
    return {"id": appt.id, "status": appt.status}


@app.get("/doctors/{doctor_id}/availability")
def check_slots(doctor_id: int, date: str, db: Session = Depends(get_db)):
    try:
        slots = services.get_available_slots(db, doctor_id, date)
        return {"doctor_id": doctor_id, "date": date, "available_slots": slots}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
def serve_chat():
    return FileResponse("static/chat.html")

@app.get("/doctor")
def serve_doctor_portal():
    return FileResponse("static/doctor.html")

import os
from datetime import date

DOCTOR_PIN = os.getenv("DOCTOR_PIN", "doctor123")


class PatientLoginRequest(BaseModel):
    name: str
    phone: str


class DoctorLoginRequest(BaseModel):
    pin: str


class ChatRequest(BaseModel):
    session_id: str
    message: str
    patient_name: Optional[str] = None
    patient_phone: Optional[str] = None


@app.post("/patient/login")
def patient_login(payload: PatientLoginRequest):
    phone = payload.phone.strip()
    name = payload.name.strip()
    if not name or not phone:
        raise HTTPException(status_code=400, detail="Name and phone number are required.")
    return {"name": name, "phone": phone}


@app.post("/doctor/login")
def doctor_login(payload: DoctorLoginRequest):
    if payload.pin != DOCTOR_PIN:
        raise HTTPException(status_code=401, detail="Invalid Doctor PIN.")
    return {"authenticated": True, "doctor_id": 1, "doctor_name": "Dr. Ahmed"}


@app.post("/chat", response_model=ChatResponse)
def chat_with_agent(payload: ChatRequest):
    history = SESSION_STORE.get(payload.session_id, [])

    # Automatically give the agent the logged-in patient's details
    user_msg = payload.message
    if not history and payload.patient_name and payload.patient_phone:
        user_msg = (
            f"[Patient logged in: Name={payload.patient_name}, "
            f"Phone={payload.patient_phone}]\n{payload.message}"
        )

    reply, updated_history = run_booking_agent(user_msg, chat_history=history)
    SESSION_STORE[payload.session_id] = updated_history[-MAX_HISTORY_MESSAGES:]
    return ChatResponse(reply=reply, session_id=payload.session_id)
