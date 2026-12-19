"""services/access.py - consent-based doctor access (the doctor can NEVER browse patients).

The PATIENT creates a "share": a 6-digit OTP and a long random link token, made together.
  * Only salted hashes are stored - never the OTP or the token.
  * OTP is valid 10 minutes and locks after 5 wrong tries. The share itself lasts 30 min or 24 h.
  * The patient chooses a scope (allergies / medicines / visits / blood highlights).
  * Revoke works instantly. Every doctor view is written to access_logs.
"""
import hmac
import secrets
from datetime import timedelta

from fastapi import HTTPException

from auth import demo_mode, hash_secret
from models import AccessGrant, AccessLog, new_id, utcnow
from services.shape import iso_z

OTP_MINUTES = 10
MAX_ATTEMPTS = 5


def _otp_hash(grant_id, otp):
    return hash_secret(f"{grant_id}:{otp}")


def _token_hash(token):
    return hash_secret(f"link:{token}")


def create_share(db, profile, scope: dict, expiry_minutes: int):
    if not demo_mode():   # a real SMS provider is a one-line swap here (send the OTP, never return it)
        raise HTTPException(501, "SMS provider is not configured. Set DEMO_MODE=true for the demo.")
    gid = new_id("shr")
    otp = f"{secrets.randbelow(1_000_000):06d}"
    token = secrets.token_urlsafe(32)
    now = utcnow()
    g = AccessGrant(id=gid, patient_id=profile.id, method="otp+link", otp_hash=_otp_hash(gid, otp),
                    token_hash=_token_hash(token), scope=scope, created_at=now,
                    expires_at=now + timedelta(minutes=expiry_minutes),
                    otp_expires_at=now + timedelta(minutes=min(OTP_MINUTES, expiry_minutes)))
    db.add(g)
    db.add(AccessLog(id=new_id("log"), grant_id=gid, patient_id=profile.id, viewer="Pending Doctor View",
                     hospital="Shared via OTP / Link", method="OTP", action="share_created", at=now))
    db.commit()
    return g, otp, token


def share_record(g, otp, token):
    return {"id": g.id, "patientId": g.patient_id, "otp": otp, "token": token, "expiresAt": iso_z(g.expires_at),
            "expiryMinutes": int((g.expires_at - g.created_at).total_seconds() // 60), "scope": g.scope,
            "revoked": g.revoked_at is not None, "createdAt": iso_z(g.created_at)}


def status_of(g):
    if g.revoked_at is not None:
        return "Revoked"
    return "Expired" if utcnow() >= g.expires_at else "Active"


def find_by_otp(db, patient_id, otp):
    now = utcnow()
    live = (db.query(AccessGrant).filter(AccessGrant.patient_id == patient_id, AccessGrant.revoked_at.is_(None),
            AccessGrant.expires_at > now, AccessGrant.otp_expires_at > now)
            .order_by(AccessGrant.created_at.desc()).all())
    open_ = [g for g in live if g.failed_attempts < MAX_ATTEMPTS]
    for g in open_:
        if hmac.compare_digest(g.otp_hash, _otp_hash(g.id, otp)):
            return g
    if open_:                       # wrong OTP: count it against the newest open share
        open_[0].failed_attempts += 1
        db.commit()
    return None


def find_by_token(db, token):
    g = db.query(AccessGrant).filter_by(token_hash=_token_hash(token)).first()
    return g if g and status_of(g) == "Active" else None


def log_view(db, g, method, ip):
    db.add(AccessLog(id=new_id("log"), grant_id=g.id, patient_id=g.patient_id,
                     viewer=f"Visiting doctor ({'OTP' if method == 'OTP' else 'secure link'})",
                     hospital="Shared by patient", method=method, action="view", ip=ip))
    db.commit()


def log_entry(db, log):
    g = db.get(AccessGrant, log.grant_id)
    return {"id": log.id, "patientId": log.patient_id, "viewerName": log.viewer, "hospital": log.hospital,
            "viewedAt": (log.at + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %I:%M %p"),
            "method": log.method, "status": status_of(g) if g else "Expired"}
