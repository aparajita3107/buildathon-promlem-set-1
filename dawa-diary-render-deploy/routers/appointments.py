from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import Appointment, new_id
from schemas import AppointmentIn
from services.shape import appointment_out, parse_date

router = APIRouter(tags=["appointments"])


@router.get("/appointments")
def list_appointments(patient_id: str | None = None, x_patient_id: str | None = Header(default=None),
                      user=Depends(current_user), db: Session = Depends(get_db)):
    p = owned_profile(db, user, patient_id or x_patient_id)
    return [appointment_out(a) for a in db.query(Appointment).filter_by(patient_id=p.id).order_by(Appointment.date)]


@router.post("/appointments")
def create_appointment(body: AppointmentIn, user=Depends(current_user), db: Session = Depends(get_db)):
    p = owned_profile(db, user, body.patient_id)
    when = parse_date(body.date)
    if when is None:
        raise HTTPException(422, "date must be YYYY-MM-DD")
    a = Appointment(id=new_id("apt"), patient_id=p.id, doctor_id=body.doctorId, doctor_name=body.doctorName, speciality=body.speciality,
                    hospital_name=body.hospitalName, date=when, time_slot=body.timeSlot, reason=body.reason,
                    reminder_day_before=body.reminderDayBefore, status="scheduled")
    db.add(a)
    db.commit()
    return appointment_out(a)
