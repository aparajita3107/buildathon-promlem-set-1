from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import Visit, new_id
from routers._common import remember_safe
from schemas import VisitIn
from services.shape import parse_date, today_ist, visit_out

router = APIRouter(tags=["visits"])


@router.get("/patients/{pid}/visits")
def list_visits(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    return [visit_out(v) for v in db.query(Visit).filter_by(patient_id=pid).order_by(Visit.visit_date.desc(), Visit.created_at.desc())]


@router.post("/patients/{pid}/visits")
def add_visit(pid: str, body: VisitIn, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    when = parse_date(body.date)
    if when is None:
        raise HTTPException(422, "date must be YYYY-MM-DD")
    v = Visit(id=new_id("vis"), patient_id=pid, visit_date=when, hospital_name=body.hospitalName, doctor_name=body.doctorName,
              reason=body.reason, notes=body.notes)
    db.add(v)
    db.commit()
    text = (f"Visit on {when.isoformat()} at {v.hospital_name or 'a hospital'} with {v.doctor_name or 'a doctor'}. "
            f"Reason: {v.reason}." + (f" Notes: {v.notes}" if v.notes else ""))
    r = remember_safe(pid, text, "visit")                 # SAVE step of the demo
    out = visit_out(v)
    out["memory_status"] = r["status"]
    return out
