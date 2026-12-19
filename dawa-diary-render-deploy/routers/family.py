from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import FamilyProfile, new_id
from schemas import FamilyIn
from services.shape import DEFAULT_VIS, profile_out

router = APIRouter(tags=["family"])


@router.get("/family/profiles")
def list_profiles(user=Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(FamilyProfile).filter_by(owner_user_id=user.id).order_by(FamilyProfile.created_at, FamilyProfile.id).all()
    return [profile_out(p) for p in rows]


@router.post("/family/profiles")
def create_profile(body: FamilyIn, user=Depends(current_user), db: Session = Depends(get_db)):
    if db.query(FamilyProfile).filter_by(owner_user_id=user.id).count() >= 20:
        raise HTTPException(422, "Too many profiles")
    p = FamilyProfile(id=new_id("pat"), owner_user_id=user.id, nickname=body.nickname, name=body.name, relation=body.relation,
                      age=body.age, blood_group=body.bloodGroup, avatar_emoji=body.avatarEmoji,
                      emergency_contact_name=body.emergencyContactName, emergency_contact_phone=body.emergencyContactPhone,
                      primary_doctor_name=body.primaryDoctorName, primary_doctor_phone=body.primaryDoctorPhone,
                      hospital_name=body.hospitalName, emergency_visibility=dict(DEFAULT_VIS))
    db.add(p)
    db.commit()
    return profile_out(p)
