"""seed.py - creates TEST DATA ONLY (copied from your frontend's demo data): 3 family profiles
(Papa, Mummy, Dadi) with allergies, medicines, visits, reports and appointments.

  python seed.py                 -> seed an empty database (main.py also does this when DEMO_MODE=true)
  python seed.py --with-memory   -> ALSO write a few test notes into Geniffy (real Geniffy calls!)
"""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from auth import DEFAULT_TEST_TOKEN, hash_secret, token_hash
from models import (AccessGrant, AccessLog, Allergy, Appointment, FamilyProfile, Medicine, MedicineDose, MedicineHistory,
                    Report, User, Visit, new_id, utcnow)
from services.shape import DEFAULT_VIS, SLOTS, today_ist

DATA = json.loads((Path(__file__).parent / "data" / "demo_seed.json").read_text(encoding="utf-8"))


def seed(db) -> bool:
    if db.query(User).count():
        return False
    today = today_ist()
    user = User(name="Sharma family (test)", role="patient_manager", token_hash=token_hash(DEFAULT_TEST_TOKEN))
    db.add(user)
    db.flush()
    for p in DATA["profiles"]:
        db.add(FamilyProfile(id=p["id"], owner_user_id=user.id, nickname=p["nickname"], name=p["name"], relation=p["relation"], age=p["age"],
                             blood_group=p["bloodGroup"], avatar_emoji=p["avatarEmoji"], emergency_contact_name=p["emergencyContactName"],
                             emergency_contact_phone=p["emergencyContactPhone"], primary_doctor_name=p["primaryDoctorName"],
                             primary_doctor_phone=p["primaryDoctorPhone"], hospital_name=p["hospitalName"],
                             emergency_visibility={**DEFAULT_VIS, **p.get("emergencyVisibility", {})}))
    db.flush()
    for a in DATA["allergies"]:
        db.add(Allergy(id=a["id"], patient_id=a["patientId"], name=a["name"], category=a["category"], severity=a["severity"]))
    for v in DATA["visits"]:
        db.add(Visit(id=v["id"], patient_id=v["patientId"], visit_date=date.fromisoformat(v["date"]), hospital_name=v["hospitalName"],
                     doctor_name=v["doctorName"], reason=v["reason"], notes=v.get("notes")))
    for r in DATA["reports"]:
        db.add(Report(id=r["id"], patient_id=r["patientId"], type=r["type"], title=r["title"], hospital_name=r["hospital"],
                      report_date=date.fromisoformat(r["date"]), image_url=r.get("imageUrl"), notes=r.get("notes"), extracted_values=r["values"]))
    for a in DATA["appointments"]:
        db.add(Appointment(id=a["id"], patient_id=a["patientId"], doctor_id=a["doctorId"], doctor_name=a["doctorName"], speciality=a["speciality"],
                           hospital_name=a["hospitalName"], date=date.fromisoformat(a["date"]), time_slot=a["timeSlot"], reason=a["reason"],
                           reminder_day_before=a["reminderDayBefore"], status=a["status"]))
    db.flush()

    started = {h["medicineId"] for h in DATA["timeline"] if h["type"] == "started"}
    for m in DATA["medicines"]:
        active = m["status"] == "active"
        start = today - timedelta(days=m["currentDay"] - 1) if active else date.fromisoformat(m["startDate"])
        times = {s: m["times"].get(s) or {"morning": "08:00", "afternoon": "14:00", "night": "21:00"}[s] for s in SLOTS if m["frequency"][s]}
        db.add(Medicine(id=m["id"], patient_id=m["patientId"], name=m["name"], dose=m["dose"],
                        frequency="-".join("1" if s in times else "0" for s in SLOTS), times=times, start_date=start, days=m["totalDays"],
                        end_date=start + timedelta(days=m["totalDays"] - 1), status=m["status"], stopped_reason=m.get("stopReason"),
                        doctor_name=m["doctorName"], hospital_name=m.get("hospitalName"), critical=bool(m.get("critical")),
                        created_at=datetime.combine(start, datetime.min.time())))
        db.flush()
        if m["id"] not in started:
            db.add(MedicineHistory(id=new_id("tl"), medicine_id=m["id"], patient_id=m["patientId"], event="started", event_date=start,
                                   by_doctor=m["doctorName"], reason=""))
        if active:   # history of the last days: everything taken, except `missedCount` doses
            missed_left, d = m.get("missedCount", 0), today - timedelta(days=1)
            while d >= max(start, today - timedelta(days=6)):
                for s in times:
                    miss = missed_left > 0
                    missed_left -= 1 if miss else 0
                    db.add(MedicineDose(medicine_id=m["id"], dose_date=d, slot=s, status="missed" if miss else "taken",
                                        taken_at=None if miss else datetime.combine(d, datetime.min.time())))
                d -= timedelta(days=1)
    for h in DATA["timeline"]:
        med = next(x for x in DATA["medicines"] if x["id"] == h["medicineId"])
        when = today - timedelta(days=med["currentDay"] - 1) if (h["type"] == "started" and med["status"] == "active") else date.fromisoformat(h["date"])
        db.add(MedicineHistory(id=h["id"], medicine_id=h["medicineId"], patient_id=h["patientId"], event=h["type"], event_date=when,
                               by_doctor=h.get("doctorName", ""), reason=h.get("reason", "")))
    # one expired past doctor view, so the patient's access log is not empty
    db.add(AccessGrant(id="shr-seed", patient_id="pat-papa", otp_hash=hash_secret("seed-not-usable"), token_hash=hash_secret("seed-not-usable-token"),
                       scope={"allergies": True, "medicines": True, "visits": True, "bloodHighlights": True, "reports": False},
                       created_at=datetime(2026, 12, 12, 4, 30), expires_at=datetime(2026, 12, 12, 5, 0), otp_expires_at=datetime(2026, 12, 12, 4, 40)))
    db.flush()
    db.add(AccessLog(id="log-1", grant_id="shr-seed", patient_id="pat-papa", viewer="Dr. Anirban Sen", hospital="City Care Hospital, Kolkata",
                     method="OTP", action="view", at=datetime(2026, 12, 12, 4, 45)))
    db.commit()
    return True


def seed_memory(db):
    """Opt-in: writes test notes to Geniffy through memory.remember (real calls, one per record)."""
    import memory
    n = 0
    for a in db.query(Allergy):
        r = memory.remember(a.patient_id, f"Allergy recorded: {a.name} ({a.category}, severity {a.severity})", "allergy", actor="seed")
        a.memory_ref_id, n = r["ref_id"], n + 1
    for v in db.query(Visit):
        memory.remember(v.patient_id, f"Visit on {v.visit_date} at {v.hospital_name} with {v.doctor_name}. Reason: {v.reason}.", "visit", actor="seed")
        n += 1
    for m in db.query(Medicine).filter_by(status="active"):
        r = memory.remember(m.patient_id, f"Medicine prescribed: {m.name}, {m.dose}, started {m.start_date}", "medicine", actor="seed")
        m.memory_ref_id, n = r["ref_id"], n + 1
    db.commit()
    return n


if __name__ == "__main__":
    from db import SessionLocal, init_db
    init_db()
    with SessionLocal() as s:
        print("Seeded." if seed(s) else "Database already has data - nothing seeded.")
        if "--with-memory" in sys.argv:
            print(f"Wrote {seed_memory(s)} test notes to memory.")
