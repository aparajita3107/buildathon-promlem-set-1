"""services/scoring.py - dose schedule, adherence, the wellness score and the weekly report.

IMPORTANT: the "health score" is a WELLNESS ENGAGEMENT score (are you keeping up with your
routine?). It is NOT a medical risk score and says nothing about disease.

Formula (0-100):  40% medicine adherence (last 7 days)
                + 20% reports up to date (newest report within 180 days)
                + 20% follow-up visits kept (past appointments that were not cancelled)
                + 20% no unacknowledged warnings
"""
from datetime import date, datetime, time as dtime, timedelta

from sqlalchemy.orm import Session

from models import (Appointment, Medicine, MedicineDose, MedicineHistory, PrescriptionWarning, Report, new_id)
from services.shape import ist_now, today_ist

GRACE = timedelta(hours=2)          # a dose is "missed" 2 hours after its time if not marked taken
SCORE_LABEL = "Wellness score - not a medical risk score"


def ensure_doses(db: Session, patient_id: str) -> None:
    """Make sure every active medicine has a dose row for the last 7 days; mark overdue ones missed;
    complete courses whose last day has passed. Called before reading medicines/home/score."""
    now, today = ist_now(), today_ist()
    meds = db.query(Medicine).filter_by(patient_id=patient_id, status="active").all()
    for m in meds:
        end = m.end_date or (m.start_date + timedelta(days=m.days - 1))
        if today > end:
            m.status = "completed"
            db.add(MedicineHistory(id=new_id("tl"), medicine_id=m.id, patient_id=patient_id, event="completed",
                                   event_date=end, by_doctor=m.doctor_name or "", reason="Course finished"))
            continue
        first = max(m.start_date, today - timedelta(days=6))
        have = {(r.dose_date, r.slot): r for r in
                db.query(MedicineDose).filter(MedicineDose.medicine_id == m.id, MedicineDose.dose_date >= first)}
        created_ist = m.created_at + timedelta(hours=5, minutes=30)
        d = first
        while d <= min(today, end):
            for slot, hhmm in (m.times or {}).items():
                sched = datetime.combine(d, dtime.fromisoformat(hhmm))
                row = have.get((d, slot))
                if row is None:
                    if sched < created_ist:      # the medicine did not exist yet at that time
                        continue
                    row = MedicineDose(medicine_id=m.id, dose_date=d, slot=slot, scheduled_at=sched, status="pending")
                    db.add(row)
                if row.status == "pending" and sched + GRACE < now:
                    row.status = "missed"
            d += timedelta(days=1)
    db.commit()


def adherence_counts(db: Session, patient_id: str, days: int = 7):
    since = today_ist() - timedelta(days=days - 1)
    ids = [m.id for m in db.query(Medicine.id).filter_by(patient_id=patient_id)]
    if not ids:
        return 0, 0
    rows = db.query(MedicineDose).filter(MedicineDose.medicine_id.in_(ids), MedicineDose.dose_date >= since).all()
    return sum(r.status == "taken" for r in rows), sum(r.status == "missed" for r in rows)


def health_score(db: Session, patient_id: str) -> dict:
    ensure_doses(db, patient_id)
    today = today_ist()
    taken, missed = adherence_counts(db, patient_id)
    adherence = 100.0 if taken + missed == 0 else 100.0 * taken / (taken + missed)

    latest = db.query(Report).filter_by(patient_id=patient_id).order_by(Report.report_date.desc()).first()
    age = (today - latest.report_date).days if latest else None
    reports = 0.0 if age is None else 100.0 if age <= 180 else 50.0 if age <= 365 else 0.0

    appts = db.query(Appointment).filter(Appointment.patient_id == patient_id, Appointment.date < today,
                                         Appointment.date >= today - timedelta(days=90)).all()
    kept = 100.0 if not appts else 100.0 * sum(a.status != "cancelled" for a in appts) / len(appts)

    unacked = (db.query(PrescriptionWarning).filter(PrescriptionWarning.patient_id == patient_id,
               PrescriptionWarning.acknowledged_at.is_(None), PrescriptionWarning.severity != "info").count())
    warns = max(0.0, 100.0 - 34.0 * unacked)

    score = round(0.4 * adherence + 0.2 * reports + 0.2 * kept + 0.2 * warns)
    return {"score": max(0, min(100, score)), "label": SCORE_LABEL, "adherencePercent": round(adherence)}


def weekly_report(db: Session, patient_id: str) -> dict:
    ensure_doses(db, patient_id)
    today = today_ist()
    start = today - timedelta(days=6)
    taken, missed = adherence_counts(db, patient_id)
    ends = []
    for m in db.query(Medicine).filter_by(patient_id=patient_id, status="active"):
        left = max(0, m.days - max(1, min(m.days, (today - m.start_date).days + 1)))
        if left <= 5:
            ends.append({"medicineName": m.name, "daysLeft": left})
    reports = (db.query(Report).filter(Report.patient_id == patient_id, Report.report_date >= today - timedelta(days=13))
               .order_by(Report.report_date.desc()).limit(5).all())
    return {"patientId": patient_id, "weekLabel": f"{start:%b %d} – {today:%b %d, %Y}",
            "dosesTaken": taken, "dosesMissed": missed,
            "adherencePercent": round(100 * taken / (taken + missed)) if taken + missed else 100,
            "upcomingCourseEnds": sorted(ends, key=lambda e: e["daysLeft"]),
            "newReports": [{"title": r.title, "date": r.report_date.isoformat(), "hospital": r.hospital_name} for r in reports],
            "healthScore": health_score(db, patient_id)["score"]}
