from datetime import datetime, timedelta
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Appointment, Doctor, Patient


def get_available_slots(db: Session, doctor_id: int, date_str: str) -> list[str]:
    """Return available 'HH:MM' slots for a doctor on a given date (YYYY-MM-DD)."""
    doctor = db.query(Doctor).filter(Doctor.id == doctor_id).first()
    if not doctor:
        raise ValueError(f"Doctor ID {doctor_id} not found.")

    target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    day_start = datetime.combine(target_date, datetime.min.time()).replace(
        hour=doctor.working_hours_start
    )
    day_end = datetime.combine(target_date, datetime.min.time()).replace(
        hour=doctor.working_hours_end
    )

    # Fetch already booked slots for that day
    booked = (
        db.query(Appointment.appointment_time)
        .filter(
            Appointment.doctor_id == doctor_id,
            Appointment.appointment_time >= day_start,
            Appointment.appointment_time < day_end,
            Appointment.status.in_(["booked", "rescheduled"]),
        )
        .all()
    )
    booked_times = {row[0] for row in booked}

    slots = []
    current = day_start
    step = timedelta(minutes=doctor.slot_duration_minutes)
    while current < day_end:
        if current not in booked_times:
            slots.append(current.strftime("%H:%M"))
        current += step

    return slots


def book_appointment(
    db: Session,
    doctor_id: int,
    patient_name: str,
    contact: str,
    date_time_str: str,
    notes: str = "",
) -> dict:
    """Create a booking. date_time_str format: 'YYYY-MM-DD HH:MM'."""
    appt_time = datetime.strptime(date_time_str, "%Y-%m-%d %H:%M")

    patient = db.query(Patient).filter(Patient.contact == contact).first()
    if not patient:
        patient = Patient(name=patient_name, contact=contact)
        db.add(patient)
        db.flush()

    appointment = Appointment(
        doctor_id=doctor_id,
        patient_id=patient.id,
        appointment_time=appt_time,
        status="booked",
        notes=notes,
    )
    db.add(appointment)

    try:
        db.commit()
        db.refresh(appointment)
    except IntegrityError:
        db.rollback()
        raise ValueError("That time slot is already booked. Please choose another slot.")

    return {
        "appointment_id": appointment.id,
        "patient": patient.name,
        "time": appointment.appointment_time.strftime("%Y-%m-%d %H:%M"),
        "status": appointment.status,
    }


def reschedule_appointment(db: Session, appointment_id: int, new_date_time_str: str) -> dict:
    """Move an existing appointment to a new 'YYYY-MM-DD HH:MM' slot."""
    appointment = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appointment:
        raise ValueError(f"Appointment #{appointment_id} not found.")

    appointment.appointment_time = datetime.strptime(new_date_time_str, "%Y-%m-%d %H:%M")
    appointment.status = "rescheduled"
    appointment.reminder_sent = False  # Trigger a fresh reminder

    try:
        db.commit()
        db.refresh(appointment)
    except IntegrityError:
        db.rollback()
        raise ValueError("The requested new slot is already taken.")

    return {
        "appointment_id": appointment.id,
        "new_time": appointment.appointment_time.strftime("%Y-%m-%d %H:%M"),
        "status": appointment.status,
    }
