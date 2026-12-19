"""auth.py - who is calling, and may they touch this patient?

Your frontend never logs in. It sends  Authorization: Bearer <test token>  on every call.
  * The default test token belongs to the seeded family (Papa, Mummy, Dadi).
  * Any other token that starts with "demo-patient" becomes a NEW, EMPTY test user (only when
    DEMO_MODE=true). That user cannot see the seeded family -> 403. This is how you demo isolation.
We store only a SHA-256 hash of the token. Doctors never log in: they get access through a
patient-created OTP or link (see routers/access.py).
"""
import hashlib
import os
import time
from collections import defaultdict, deque

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from db import get_db
from models import FamilyProfile, User

DEFAULT_TEST_TOKEN = "demo-patient-bearer-token-2026"


def hash_secret(value: str) -> str:
    pepper = os.getenv("APP_SECRET", "dev-only-secret-change-me")
    return hashlib.sha256((pepper + value).encode()).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def demo_mode() -> bool:
    return os.getenv("DEMO_MODE", "true").lower() == "true"


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    token = authorization[7:].strip()
    if not token or len(token) > 200:
        raise HTTPException(401, "Invalid token")
    th = token_hash(token)
    user = db.query(User).filter(User.token_hash == th).first()
    if user:
        return user
    if demo_mode() and token.startswith("demo-patient"):
        user = User(name="Test user", phone_hash=th[:16], role="patient_manager", token_hash=th)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    raise HTTPException(401, "Unknown token")


def owned_profile(db: Session, user: User, patient_id: str | None) -> FamilyProfile:
    """The ownership rule: 403 unless this user manages this patient profile.
    (Same 403 whether the profile does not exist or belongs to someone else - no information leak.)"""
    p = db.get(FamilyProfile, patient_id) if patient_id else None
    if p is None or p.owner_user_id != user.id:
        raise HTTPException(403, "You do not have access to this patient")
    return p


# ---- tiny in-memory rate limiter (per IP). For many servers, swap for Redis. ----
_hits: dict = defaultdict(deque)


def rate_limit(name: str, max_calls: int, per_seconds: int):
    def dep(request: Request):
        if os.getenv("RATE_LIMIT_DISABLED") == "1":
            return
        key = (name, request.client.host if request.client else "?")
        now = time.monotonic()
        q = _hits[key]
        while q and now - q[0] > per_seconds:
            q.popleft()
        if len(q) >= max_calls:
            raise HTTPException(429, "Too many requests. Please wait a minute.")
        q.append(now)
    return dep
