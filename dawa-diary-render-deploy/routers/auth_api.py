"""routers/auth_api.py - additive user signup/login endpoints.

Does NOT modify existing auth.py or demo-token behavior:
  * POST /auth/signup  -> creates a new isolated user + starter profile, returns bearer token
  * POST /auth/login   -> verifies password hash, returns a fresh bearer token
  * GET  /auth/me      -> returns the signed-in user's basic profile
  * POST /auth/logout  -> clears token hash (leaves the seeded demo token intact)
"""
import hashlib
import hmac
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from auth import DEFAULT_TEST_TOKEN, current_user, rate_limit, token_hash
from db import get_db
from models import FamilyProfile, User, new_id
from services.shape import DEFAULT_VIS

router = APIRouter(prefix="/auth", tags=["auth"])


class _AuthIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class SignupIn(_AuthIn):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=6, max_length=200)
    language: Literal["en", "bn", "hi"] = "en"


class LoginIn(_AuthIn):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return f"scrypt${salt}${dk.hex()}"


def _verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    parts = stored.split("$")
    if len(parts) != 3:
        return False
    _, salt, expected_hex = parts
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return hmac.compare_digest(dk.hex(), expected_hex)


def _user_out(user: User) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "language": user.language,
    }


@router.post("/signup")
def signup(body: SignupIn, db: Session = Depends(get_db), _=Depends(rate_limit("signup", 15, 60))):
    email = body.email.lower()
    if "@" not in email or "." not in email.split("@", 1)[-1]:
        raise HTTPException(422, "Please enter a valid email address")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "An account with this email already exists")

    raw_token = f"user-tok-{secrets.token_urlsafe(32)}"
    user = User(
        name=body.name,
        email=email,
        role="patient_manager",
        token_hash=token_hash(raw_token),
        password_hash=_hash_password(body.password),
        language=body.language,
    )
    db.add(user)
    db.flush()

    # Give every newly registered user their own isolated starter profile + Geniffy space.
    profile = FamilyProfile(
        id=new_id("pat"),
        owner_user_id=user.id,
        nickname=body.name.split()[0][:60] or "Self",
        name=body.name,
        relation="Self",
        age=30,
        avatar_emoji="🙂",
        emergency_visibility={**DEFAULT_VIS},
    )
    db.add(profile)
    db.commit()
    db.refresh(user)
    return {"token": raw_token, "user": _user_out(user), "defaultPatientId": profile.id}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db), _=Depends(rate_limit("login", 20, 60))):
    email = body.email.lower()
    user = db.query(User).filter(User.email == email).first()
    if user is None or not _verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")

    raw_token = f"user-tok-{secrets.token_urlsafe(32)}"
    user.token_hash = token_hash(raw_token)
    db.commit()
    db.refresh(user)

    first = db.query(FamilyProfile).filter_by(owner_user_id=user.id).order_by(FamilyProfile.created_at).first()
    return {"token": raw_token, "user": _user_out(user), "defaultPatientId": first.id if first else None}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return _user_out(user)


@router.post("/logout")
def logout(user: User = Depends(current_user), db: Session = Depends(get_db)):
    # Never invalidate the shared seeded demo token so demo access always keeps working.
    if user.token_hash != token_hash(DEFAULT_TEST_TOKEN):
        user.token_hash = None
        db.commit()
    return {"loggedOut": True}
