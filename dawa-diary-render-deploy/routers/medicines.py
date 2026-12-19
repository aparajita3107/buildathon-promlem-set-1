from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import Medicine, MedicineDose, MedicineHistory, new_id, utcnow
from routers._common import remember_safe
from schemas import DoseChangeIn, DoseIn, StopIn
from services.scoring import ensure_doses
from services.shape import (medicine_out, parse_date, timeline_out, today_ist, unacked_warnings, warning_out)

router = APIRouter(tags=["medicines"])


def _owned_medicine(db, user, mid):
    """None if the medicine does not exist (the frontend type is `Medicine | null`); 403 if it is someone else's."""
    m = db.get(Medicine, mid)
    if m is not None:
        owned_profile(db, user, m.patient_id)
    return m


@router.get("/patients/{pid}/medicines")
def list_medicines(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    ensure_doses(db, pid)
    meds = db.query(Medicine).filter_by(patient_id=pid).all()
    meds.sort(key=lambda m: (m.status != "active", -m.created_at.timestamp()))
    names = {m.id: m.name for m in meds}
    hist = db.query(MedicineHistory).filter_by(patient_id=pid).order_by(MedicineHistory.event_date.desc()).all()
    return {"medicines": [medicine_out(db, m) for m in meds],
            "timeline": [timeline_out(h, names.get(h.medicine_id, "")) for h in hist],
            "warnings": [warning_out(w) for w in unacked_warnings(db, pid)]}


@router.post("/medicines/{mid}/dose")
def record_dose(mid: str, body: DoseIn, user=Depends(current_user), db: Session = Depends(get_db)):
    m = _owned_medicine(db, user, mid)
    if m is None:
        return None
    today = today_ist()
    d = parse_date(body.date, today)
    if d > today or d < today - timedelta(days=7):
        raise HTTPException(422, "date must be within the last 7 days")
    row = db.query(MedicineDose).filter_by(medicine_id=mid, dose_date=d, slot=body.slot).first()
    if row is None:
        row = MedicineDose(medicine_id=mid, dose_date=d, slot=body.slot)
        db.add(row)
    row.status = body.status
    row.taken_at = utcnow() if body.status == "taken" else None
    db.commit()
    return medicine_out(db, m)


@router.post("/medicines/{mid}/stop")
def stop_medicine(mid: str, body: StopIn, user=Depends(current_user), db: Session = Depends(get_db)):
    m = _owned_medicine(db, user, mid)
    if m is None:
        return None
    if m.status == "active":
        today = today_ist()
        m.status, m.stopped_reason = "stopped", body.reason
        db.add(MedicineHistory(id=new_id("tl"), medicine_id=m.id, patient_id=m.patient_id, event="stopped", event_date=today,
                               by_doctor=m.doctor_name or "", reason=body.reason))
        db.commit()
        # correct(): the old "medicine started" memory is marked outdated and the new truth is saved
        r = remember_safe(m.patient_id, f"{m.name} was stopped on {today.isoformat()}. Reason: {body.reason}",
                          "correction", replaces=m.memory_ref_id)
        m.memory_ref_id = r["ref_id"] or m.memory_ref_id
        db.commit()
    return medicine_out(db, m)


@router.post("/medicines/{mid}/dose-change")
def change_dose(mid: str, body: DoseChangeIn, user=Depends(current_user), db: Session = Depends(get_db)):
    """EXTRA endpoint (your frontend has no dose-change screen yet): changes the dose and calls correct()."""
    m = _owned_medicine(db, user, mid)
    if m is None:
        return None
    if m.status != "active":
        raise HTTPException(422, "Only an active medicine can change dose")
    today, old = today_ist(), m.dose
    m.dose = body.newDose
    by = body.doctorName or m.doctor_name or ""
    db.add(MedicineHistory(id=new_id("tl"), medicine_id=m.id, patient_id=m.patient_id, event="dose_changed", old_value=old,
                           new_value=body.newDose, event_date=today, by_doctor=by, reason=body.reason))
    db.commit()
    r = remember_safe(m.patient_id, f"{m.name} dose changed from {old} to {body.newDose} on {today.isoformat()}"
                      + (f" by {by}" if by else ""), "correction", replaces=m.memory_ref_id)
    m.memory_ref_id = r["ref_id"] or m.memory_ref_id
    db.commit()
    out = medicine_out(db, m)
    out["memory_status"] = r["status"]
    return out
