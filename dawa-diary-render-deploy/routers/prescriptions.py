"""Scan -> check -> save. The clash check runs on the SERVER at check time AND again inside save,
so the frontend cannot skip it."""
import logging
import os
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, UploadFile
from sqlalchemy.orm import Session

from auth import current_user, demo_mode, owned_profile, rate_limit
from db import SessionLocal, get_db
from models import Medicine, MedicineHistory, Prescription, PrescriptionWarning, Visit, new_id, utcnow
from routers._common import remember_safe
from schemas import CheckIn, SaveIn
from services import clash, scan
from services.scoring import ensure_doses
from services.shape import DEFAULT_TIMES, SLOTS, active_allergies, parse_date, today_ist

router = APIRouter(tags=["prescriptions"])
log = logging.getLogger("dawa.rx")


def _run_check(db, profile, meds):
    allergies = [a.name for a in active_allergies(db, profile.id)]
    active = db.query(Medicine).filter_by(patient_id=profile.id, status="active").all()
    found = clash.check_medicines([{"id": m.id, "name": m.name} for m in meds], allergies, [{"name": a.name} for a in active])
    for w in found:
        w["acknowledged"] = False
    return found


@router.post("/prescriptions/scan")
def scan_prescription(image: UploadFile | None = File(default=None), x_patient_id: str | None = Header(default=None),
                      user=Depends(current_user), db: Session = Depends(get_db), _=Depends(rate_limit("scan", 20, 60))):
    p = owned_profile(db, user, x_patient_id)       # the app sends the patient in the X-Patient-Id header
    rx_id = new_id("rx")
    path = None
    if image is None:                                # the "try demo sample" button sends no file
        if not demo_mode():
            raise HTTPException(422, "No image received")
        draft = scan.sample_prescription()
    else:
        jpeg = scan.clean_image(image.file.read(scan.MAX_BYTES + 1))
        draft = scan.scan_bytes(jpeg)
        folder = Path(os.getenv("PRIVATE_UPLOAD_DIR", "private_uploads")) / p.id   # private: not served by any route
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{rx_id}.jpg").write_bytes(jpeg)
        path = f"{p.id}/{rx_id}.jpg"
    for i, m in enumerate(draft["medicines"]):
        m["id"] = f"draft-{rx_id}-{i}"
    db.add(Prescription(id=rx_id, patient_id=p.id, image_path=path, extracted_json=draft, status="draft",
                        scan_confidence={"overall": draft.get("scanConfidence"), "low": draft.get("lowConfidenceFields", [])}))
    db.commit()
    return {**draft, "draftId": rx_id}


@router.post("/prescriptions/check")
def check_prescription(body: CheckIn, user=Depends(current_user), db: Session = Depends(get_db)):
    p = owned_profile(db, user, body.patient_id)
    return {"warnings": _run_check(db, p, body.medicines)}


def _remember_medicines(patient_id, items):
    """Runs AFTER the response is sent, so slow memory calls never delay the screen."""
    for med_id, text in items:
        r = remember_safe(patient_id, text, "medicine")
        if r["ref_id"]:
            with SessionLocal() as s:
                m = s.get(Medicine, med_id)
                if m:
                    m.memory_ref_id = r["ref_id"]
                    s.commit()


@router.post("/prescriptions/save")
def save_prescription(body: SaveIn, background: BackgroundTasks, user=Depends(current_user), db: Session = Depends(get_db)):
    p = owned_profile(db, user, body.patient_id)
    rx = body.prescription
    meds_in = [m for m in rx.medicines if m.name.strip()]
    if not meds_in:
        raise HTTPException(422, "There are no medicines to save")
    warnings = _run_check(db, p, rx.medicines)              # server-side: the client's warnings are NOT trusted
    acked = {w.id for w in body.warnings if w.acknowledged}
    today = today_ist()
    when = min(parse_date(rx.date, today), today)

    visit = Visit(id=new_id("vis"), patient_id=p.id, visit_date=when, hospital_name=rx.hospitalName, doctor_name=rx.doctorName,
                  reason=rx.reason or "Prescription", notes=rx.doctorNotes or None)
    db.add(visit)
    db.flush()
    draft = db.get(Prescription, rx.draftId) if rx.draftId else None
    if draft is None or draft.patient_id != p.id or draft.status != "draft":
        draft = Prescription(id=new_id("rx"), patient_id=p.id)
        db.add(draft)
    draft.visit_id, draft.status = visit.id, "confirmed"
    draft.doctor_name, draft.hospital_name, draft.prescribed_date, draft.doctor_notes = rx.doctorName, rx.hospitalName, when, rx.doctorNotes
    draft.extracted_json = rx.model_dump()

    to_remember, names = [], []
    for m in meds_in:
        slots = [s for s in SLOTS if getattr(m, s)] or ["morning"]       # nothing ticked -> morning
        generics = clash.resolve(m.name)
        med = Medicine(id=new_id("med"), patient_id=p.id, prescription_id=draft.id, name=m.name.strip(), generic_name=generics[0] if generics else None,
                       dose=m.dose.strip(), frequency="-".join("1" if s in slots else "0" for s in SLOTS),
                       times={s: DEFAULT_TIMES[s] for s in slots}, start_date=today, days=m.days,
                       end_date=today + timedelta(days=m.days - 1), status="active", doctor_name=rx.doctorName,
                       hospital_name=rx.hospitalName or None, critical=any(g in clash.CRITICAL_GENERICS for g in generics))
        db.add(med)
        db.flush()
        db.add(MedicineHistory(id=new_id("tl"), medicine_id=med.id, patient_id=p.id, event="started", event_date=today,
                               by_doctor=rx.doctorName, reason=rx.reason))
        names.append(med.name)
        to_remember.append((med.id, f"Medicine prescribed: {med.name}, {med.dose or 'dose not written'}, "
                                    f"{med.frequency} for {med.days} days, started {today.isoformat()}"
                                    + (f", prescribed by {rx.doctorName}" if rx.doctorName else "")))
    for w in warnings:
        db.add(PrescriptionWarning(id=f"{draft.id}:{w['id']}", patient_id=p.id, prescription_id=draft.id, type=w["type"],
                                   severity=w["severity"], medicine_a=w["medicine_a"], medicine_b_or_allergy=w["medicine_b_or_allergy"] or None,
                                   message={"en": w["message_en"], "hi": w["message_hi"], "bn": w["message_bn"]},
                                   acknowledged_at=utcnow() if (w["id"] in acked or w["severity"] == "info") else None))
    db.commit()
    ensure_doses(db, p.id)

    visit_text = (f"Visit on {when.isoformat()} at {visit.hospital_name or 'a hospital'} with {visit.doctor_name or 'a doctor'}. "
                  f"Reason: {visit.reason}. Medicines prescribed: {', '.join(names)}."
                  + (f" Doctor notes: {rx.doctorNotes[:300]}" if rx.doctorNotes else ""))
    r = remember_safe(p.id, visit_text, "visit")                   # SAVE step of the demo
    background.add_task(_remember_medicines, p.id, to_remember)
    return {"saved": True, "medicinesAdded": len(meds_in), "warningsSaved": len(warnings), "prescriptionId": draft.id,
            "memory_status": r["status"]}
