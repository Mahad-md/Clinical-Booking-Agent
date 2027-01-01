from datetime import datetime, timedelta
import os
import smtplib
from email.message import EmailMessage

from app.database import SessionLocal
from app.models import Appointment


def send_email_reminder(to_email: str, patient_name: str, appt_time: str):
    """Send an email reminder via SMTP (Gmail App Password)."""
    sender = os.getenv("SMTP_EMAIL")
    password = os.getenv("SMTP_APP_PASSWORD")

    if not sender or not password or "@" not in to_email:
        # Fallback for local testing / phone-only contacts
        print(f"[REMINDER LOG] To: {patient_name} ({to_email}) | Slot: {appt_time}")
        return

    msg = EmailMessage()
    msg["Subject"] = "Clinic Appointment Reminder"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(
        f"Hi {patient_name},\n\n"
        f"This is a friendly reminder about your upcoming appointment on {appt_time}.\n"
        f"Please reply in the clinic chat if you need to reschedule."
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(sender, password)
        smtp.send_message(msg)


def check_and_send_reminders():
    """Find booked/rescheduled appointments happening in the next 24 hours."""
    now = datetime.utcnow()
    window_end = now + timedelta(hours=24)

    with SessionLocal() as db:
        upcoming = (
            db.query(Appointment)
            .filter(
                Appointment.status.in_(["booked", "rescheduled"]),
                Appointment.reminder_sent == False,
                Appointment.appointment_time >= now,
                Appointment.appointment_time <= window_end,
            )
            .all()
        )

        for appt in upcoming:
            formatted_time = appt.appointment_time.strftime("%Y-%m-%d %H:%M")
            send_email_reminder(appt.patient.contact, appt.patient.name, formatted_time)
            appt.reminder_sent = True

        if upcoming:
            db.commit()
