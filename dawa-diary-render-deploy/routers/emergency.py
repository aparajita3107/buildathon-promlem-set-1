"""Emergency card (minimal, opt-in fields only) and the SOS button."""
from urllib.parse import quote

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import AuditLog, Medicine, SosEvent, new_id, utcnow
from schemas import EmergencyVisibilityIn, SosIn
from services.shape import DEFAULT_VIS, active_allergies, iso_z

router = APIRouter(tags=["emergency"])
EMERGENCY_SEVERITIES = {"Severe"}          # only severe allergies go on the card (one place to change)


@router.get("/emergency/{pid}")
def emergency_card(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    """ONLY what the patient opted in to. Never visits, reports or history. Hidden fields come back empty."""
    p = owned_profile(db, user, pid)
    vis = {**DEFAULT_VIS, **(p.emergency_visibility or {})}
    allergies = [f"{a.name} ({a.severity})" for a in active_allergies(db, pid) if a.severity in EMERGENCY_SEVERITIES]
    crit = [f"{m.name} ({m.dose})" if m.dose else m.name
            for m in db.query(Medicine).filter_by(patient_id=pid, status="active", critical=True)]
    return {"patientId": pid, "name": p.name if vis["showName"] else "", "age": p.age if vis["showAge"] else 0,
            "bloodGroup": p.blood_group if vis["showBloodGroup"] else "", "allergies": allergies if vis["showAllergies"] else [],
            "criticalMedicines": crit if vis["showCriticalMedicines"] else [],
            "emergencyContactName": p.emergency_contact_name if vis["showEmergencyContact"] else "",
            "emergencyContactPhone": p.emergency_contact_phone if vis["showEmergencyContact"] else "",
            "doctorName": p.primary_doctor_name if vis["showDoctor"] else "",
            "doctorPhone": p.primary_doctor_phone if vis["showDoctor"] else "", "visibility": vis, "updatedAt": iso_z(utcnow())}


@router.put("/emergency/{pid}/visibility")
def set_visibility(pid: str, body: EmergencyVisibilityIn, user=Depends(current_user), db: Session = Depends(get_db)):
    """EXTRA endpoint (the app currently keeps these toggles on the device only)."""
    p = owned_profile(db, user, pid)
    p.emergency_visibility = body.model_dump()
    db.commit()
    return p.emergency_visibility


@router.post("/sos")
def sos(body: SosIn, user=Depends(current_user), db: Session = Depends(get_db)):
    """Stores the event and PREPARES the message. Sending is simulated (no real SMS in the demo)."""
    p = owned_profile(db, user, body.patient_id)
    sev = [f"{a.name} ({a.severity})" for a in active_allergies(db, p.id)]
    loc = {"lat": body.lat, "lng": body.lng} if body.lat is not None and body.lng is not None else None
    msg = (f"EMERGENCY SOS for {p.name} (age {p.age}, blood group {p.blood_group or 'not recorded'}). "
           f"Allergies: {', '.join(sev) if sev else 'none recorded'}. "
           + (f"Location: https://maps.google.com/?q={loc['lat']},{loc['lng']}. " if loc else "Location not shared. ")
           + "Please call immediately and arrange urgent medical help.")
    contacts = []
    if p.emergency_contact_phone:
        contacts.append({"name": p.emergency_contact_name or "Emergency contact", "phone": p.emergency_contact_phone, "channel": "SMS / WhatsApp (simulated)"})
    if p.primary_doctor_phone:
        contacts.append({"name": p.primary_doctor_name or "Doctor", "phone": p.primary_doctor_phone, "channel": "Call alert (simulated)"})
    ev = SosEvent(id=new_id("sos"), patient_id=p.id, location=loc, contacts_notified=contacts)
    db.add(ev)
    db.add(AuditLog(actor=f"user:{user.id}", action="sos_triggered", patient_id=p.id))
    db.commit()
    return {"alertId": ev.id, "sentAt": iso_z(ev.at), "preparedMessage": msg, "contactsNotified": contacts, "simulated": True}
