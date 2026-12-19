"""services/shape.py - turns database rows into the exact JSON your frontend expects (camelCase)."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from models import Allergy, Appointment, Medicine, MedicineDose, MedicineHistory, PrescriptionWarning, Report, utcnow  # noqa: F401 (utcnow re-exported)

IST = ZoneInfo("Asia/Kolkata")
SLOTS = ("morning", "afternoon", "night")
DEFAULT_TIMES = {"morning": "08:00", "afternoon": "14:00", "night": "21:00"}
DEFAULT_VIS = {"showName": True, "showAge": True, "showBloodGroup": True, "showAllergies": True,
               "showCriticalMedicines": True, "showEmergencyContact": True, "showDoctor": True}


def ist_now() -> datetime:
    return datetime.now(IST).replace(tzinfo=None)


def today_ist() -> date:
    return ist_now().date()


def iso_z(dt):
    return dt.isoformat(timespec="seconds") + "Z" if dt else None


def parse_date(s, default=None):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return default


def clean(d: dict) -> dict:
    """Drop keys whose value is None so optional fields are simply absent (TypeScript `field?:`)."""
    return {k: v for k, v in d.items() if v is not None}


def profile_out(p):
    return {"id": p.id, "nickname": p.nickname, "name": p.name, "relation": p.relation, "age": p.age,
            "bloodGroup": p.blood_group, "avatarEmoji": p.avatar_emoji,
            "emergencyContactName": p.emergency_contact_name, "emergencyContactPhone": p.emergency_contact_phone,
            "primaryDoctorName": p.primary_doctor_name, "primaryDoctorPhone": p.primary_doctor_phone,
            "hospitalName": p.hospital_name, "emergencyVisibility": {**DEFAULT_VIS, **(p.emergency_visibility or {})}}


def allergy_out(a):
    return {"id": a.id, "patientId": a.patient_id, "name": a.name, "category": a.category, "severity": a.severity}


def visit_out(v):
    return clean({"id": v.id, "patientId": v.patient_id, "date": v.visit_date.isoformat(),
                  "hospitalName": v.hospital_name, "doctorName": v.doctor_name, "reason": v.reason, "notes": v.notes})


def report_out(r):
    return clean({"id": r.id, "patientId": r.patient_id, "type": r.type, "title": r.title, "hospital": r.hospital_name,
                  "date": r.report_date.isoformat(), "imageUrl": r.image_url, "notes": r.notes,
                  "values": r.extracted_values or []})


def appointment_out(a):
    return {"id": a.id, "patientId": a.patient_id, "doctorId": a.doctor_id, "doctorName": a.doctor_name,
            "speciality": a.speciality, "hospitalName": a.hospital_name, "date": a.date.isoformat(),
            "timeSlot": a.time_slot, "reason": a.reason, "reminderDayBefore": a.reminder_day_before,
            "status": a.status}


def warning_out(w):
    m = w.message or {}
    return {"id": w.id, "type": w.type, "severity": w.severity, "medicineName": w.medicine_a,
            "relatedTo": w.medicine_b_or_allergy or "", "message_en": m.get("en", ""),
            "message_hi": m.get("hi", ""), "message_bn": m.get("bn", ""),
            "acknowledged": w.acknowledged_at is not None}


def medicine_out(db: Session, m: Medicine, today: date | None = None) -> dict:
    """A Medicine as the frontend wants it, including the computed fields."""
    today = today or today_ist()
    times = m.times or {}
    freq = {s: s in times for s in SLOTS}
    end = m.end_date or (m.start_date + timedelta(days=m.days - 1))
    if m.status == "completed":
        current = m.days
    elif m.status == "stopped":
        stop = (db.query(MedicineHistory).filter_by(medicine_id=m.id, event="stopped")
                .order_by(MedicineHistory.event_date.desc()).first())
        current = max(1, ((stop.event_date if stop else today) - m.start_date).days + 1)
    else:
        current = max(1, min(m.days, (today - m.start_date).days + 1))
    todays = {r.slot: r.status for r in db.query(MedicineDose).filter_by(medicine_id=m.id, dose_date=today)}
    missed = (db.query(MedicineDose).filter(MedicineDose.medicine_id == m.id, MedicineDose.status == "missed",
                                            MedicineDose.dose_date >= today - timedelta(days=6)).count())
    return clean({"id": m.id, "patientId": m.patient_id, "name": m.name, "dose": m.dose, "frequency": freq,
                  "times": times, "totalDays": m.days, "currentDay": current, "startDate": m.start_date.isoformat(),
                  "status": m.status, "stopReason": m.stopped_reason, "doctorName": m.doctor_name,
                  "hospitalName": m.hospital_name, "critical": m.critical,
                  "todayDoses": {s: todays.get(s, "pending") for s in times}, "missedCount": missed})


def timeline_out(h, medicine_name):
    return clean({"id": h.id, "patientId": h.patient_id, "medicineId": h.medicine_id, "medicineName": medicine_name,
                  "type": h.event, "date": h.event_date.isoformat(), "doctorName": h.by_doctor or "",
                  "reason": h.reason or "", "oldValue": h.old_value, "newValue": h.new_value})


def active_allergies(db, pid):
    return db.query(Allergy).filter_by(patient_id=pid).order_by(Allergy.created_at).all()


def unacked_warnings(db, pid):
    return (db.query(PrescriptionWarning)
            .filter(PrescriptionWarning.patient_id == pid, PrescriptionWarning.acknowledged_at.is_(None),
                    PrescriptionWarning.severity != "info").all())
