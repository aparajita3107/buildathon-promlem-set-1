from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from schemas import SummaryIn
from services.summary import build_summary

router = APIRouter(tags=["doctor"])


@router.post("/doctor/summary")
def doctor_summary(body: SummaryIn, user=Depends(current_user), db: Session = Depends(get_db)):
    """RETRIEVE step: DB facts + recall(patient, reason) from memory. Owner (family manager) only."""
    p = owned_profile(db, user, body.patient_id)
    return build_summary(db, p, body.reason)
