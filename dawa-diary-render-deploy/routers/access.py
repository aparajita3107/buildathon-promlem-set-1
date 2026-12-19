"""Consent-based doctor access. Doctors never log in or browse: they only get what the patient shares."""
from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from auth import current_user, owned_profile, rate_limit
from db import get_db
from models import AccessGrant, AccessLog, AuditLog, FamilyProfile, Visit
from schemas import OtpRequestIn, RevokeIn, VerifyIn
from services import access as acc
from services.shape import iso_z, utcnow
from services.summary import build_summary

router = APIRouter(tags=["access"])


def _doctor_view(db, g, method, request):
    """Builds the read-only summary for a valid grant, logs the view. No ids or names in the URL."""
    profile = db.get(FamilyProfile, g.patient_id)
    last = db.query(Visit).filter_by(patient_id=g.patient_id).order_by(Visit.visit_date.desc(), Visit.created_at.desc()).first()
    cue = last.reason if last else "General check-up"            # decision 3: cue = latest visit reason
    acc.log_view(db, g, method, request.client.host if request.client else None)
    summary = build_summary(db, profile, f"Latest visit: {cue}", scope=g.scope, cue=cue)
    return {"valid": True, "expiresAt": iso_z(g.expires_at), "summary": summary, "scope": g.scope}


@router.post("/access/request-otp")
def request_otp(body: OtpRequestIn, user=Depends(current_user), db: Session = Depends(get_db),
                _=Depends(rate_limit("otp", 10, 60))):
    p = owned_profile(db, user, body.patient_id)
    g, otp, token = acc.create_share(db, p, body.scope.model_dump(), body.expiry_minutes)
    db.add(AuditLog(actor=f"user:{user.id}", action="access_share_created", patient_id=p.id))
    db.commit()
    return acc.share_record(g, otp, token)


@router.post("/access/verify-otp")
def verify_otp(body: VerifyIn, request: Request, db: Session = Depends(get_db), _=Depends(rate_limit("verify", 10, 60))):
    """Doctor side. Wrong / expired / revoked / locked all answer 200 {"valid": false} (the app reads that flag)."""
    g = acc.find_by_otp(db, body.patient_id, body.otp) if body.otp.isdigit() else None
    return _doctor_view(db, g, "OTP", request) if g else {"valid": False}


@router.get("/access/link/{token}")
def open_link(token: str, request: Request, db: Session = Depends(get_db), _=Depends(rate_limit("link", 20, 60))):
    g = acc.find_by_token(db, token) if 20 <= len(token) <= 100 else None
    return _doctor_view(db, g, "Link", request) if g else {"valid": False}


@router.post("/access/revoke")
def revoke(body: RevokeIn, user=Depends(current_user), db: Session = Depends(get_db)):
    """The app passes either the share id or an access-log id; both work."""
    g = db.get(AccessGrant, body.access_id)
    if g is None:
        log = db.get(AccessLog, body.access_id)
        g = db.get(AccessGrant, log.grant_id) if log else None
    if g is None:
        return {"revoked": False}
    owned_profile(db, user, g.patient_id)
    if g.revoked_at is None:
        g.revoked_at = utcnow()
        db.add(AuditLog(actor=f"user:{user.id}", action="access_revoked", patient_id=g.patient_id))
        db.commit()
    return {"revoked": True}


@router.get("/access/log")
def access_log(patient_id: str | None = None, x_patient_id: str | None = Header(default=None),
               user=Depends(current_user), db: Session = Depends(get_db)):
    p = owned_profile(db, user, patient_id or x_patient_id)
    rows = db.query(AccessLog).filter_by(patient_id=p.id).order_by(AccessLog.at.desc()).limit(100).all()
    return [acc.log_entry(db, r) for r in rows]
