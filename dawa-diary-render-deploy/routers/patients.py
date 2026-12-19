"""Home dashboard, health score and weekly report."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import Allergy, Appointment, Medicine, MedicineDose, Report
from services.scoring import ensure_doses, health_score, weekly_report
from services.shape import (SLOTS, allergy_out, appointment_out, clean, medicine_out, profile_out, report_out,
                            today_ist, unacked_warnings)

router = APIRouter(tags=["patients"])


@router.get("/patients/{pid}/home")
def home(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    p = owned_profile(db, user, pid)
    ensure_doses(db, pid)
    today = today_ist()
    meds = db.query(Medicine).filter_by(patient_id=pid, status="active").order_by(Medicine.created_at.desc(), Medicine.id).all()
    out = [medicine_out(db, m, today) for m in meds]
    next_dose = None
    for slot in SLOTS:                                   # first slot of the day that still has a pending/missed dose
        for m in out:
            if slot in m["times"] and m["todayDoses"].get(slot) != "taken":
                next_dose = {"medicine": m, "slot": slot, "time": m["times"][slot]}
                break
        if next_dose:
            break
    appt = (db.query(Appointment).filter(Appointment.patient_id == pid, Appointment.status == "scheduled", Appointment.date >= today)
            .order_by(Appointment.date).first())
    report = db.query(Report).filter_by(patient_id=pid).order_by(Report.report_date.desc(), Report.created_at.desc()).first()
    return clean({"profile": profile_out(p), "nextDose": next_dose,
                  "nextAppointment": appointment_out(appt) if appt else None,
                  "latestReport": report_out(report) if report else None,
                  "allergies": [allergy_out(a) for a in db.query(Allergy).filter_by(patient_id=pid).order_by(Allergy.created_at)],
                  "healthScore": health_score(db, pid), "unacknowledgedWarningsCount": len(unacked_warnings(db, pid))})


@router.get("/patients/{pid}/health-score")
def score(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    return health_score(db, pid)


@router.get("/patients/{pid}/weekly-report")
def weekly(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    return weekly_report(db, pid)
