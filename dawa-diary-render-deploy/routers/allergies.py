from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import Allergy, new_id
from routers._common import remember_safe
from schemas import AllergyIn
from services.shape import allergy_out

router = APIRouter(tags=["allergies"])


@router.get("/patients/{pid}/allergies")
def list_allergies(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    return [allergy_out(a) for a in db.query(Allergy).filter_by(patient_id=pid).order_by(Allergy.created_at, Allergy.id)]


@router.post("/patients/{pid}/allergies")
def add_allergy(pid: str, body: AllergyIn, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    a = Allergy(id=new_id("alg"), patient_id=pid, name=body.name, category=body.category, severity=body.severity)
    db.add(a)
    db.commit()
    r = remember_safe(pid, f"Allergy recorded: {a.name} ({a.category}, severity {a.severity})", "allergy")
    a.memory_ref_id = r["ref_id"]
    db.commit()
    return allergy_out(a)


@router.delete("/patients/{pid}/allergies")
async def delete_allergy(pid: str, request: Request, allergy_id: str | None = None,
                         user=Depends(current_user), db: Session = Depends(get_db)):
    """The frontend sends the id in the query string AND the JSON body; we accept either."""
    owned_profile(db, user, pid)
    if not allergy_id:
        try:
            allergy_id = (await request.json()).get("allergy_id")
        except Exception:
            allergy_id = None
    a = db.get(Allergy, allergy_id) if allergy_id else None
    if a is None or a.patient_id != pid:
        return {"deleted": False}
    name, ref = a.name, a.memory_ref_id
    db.delete(a)
    db.commit()
    remember_safe(pid, f"Allergy removed from record: {name}", "correction", replaces=ref)
    return {"deleted": True}
