"""services/summary.py - the 30-second doctor summary.

Built ONLY from stored facts (database + memory). No AI writes or rephrases anything, so it cannot
invent a medical claim, and it is fast. Each line has a source tag in `memoryBriefingSources`
("database", "memory" or "request") - an extra field your frontend simply ignores.
"""
import re
from datetime import datetime

import memory
from models import Medicine, Report, Visit
from services import clash
from services.scoring import ensure_doses
from services.shape import active_allergies, allergy_out, medicine_out, unacked_warnings, visit_out, warning_out, iso_z, utcnow

FULL_SCOPE = {"allergies": True, "medicines": True, "visits": True, "bloodHighlights": True, "reports": False}
KIND_SCOPE = {"visit": "visits", "medicine": "medicines", "correction": "medicines", "allergy": "allergies", "lab_test": "bloodHighlights", "note": "visits"}
_PREFIX = re.compile(r"^\[\w+\]\s*")
_SUFFIX = re.compile(r"\s*\(recorded [\d-]+\)\s*$")


def _words(text):
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower())}


def _body(text):
    return _SUFFIX.sub("", _PREFIX.sub("", text or "")).strip()


def build_summary(db, profile, reason, scope=None, cue=None):
    scope = {**FULL_SCOPE, **(scope or {})}
    ensure_doses(db, profile.id)
    reason = (reason or "").strip() or "General check-up"

    allergies = active_allergies(db, profile.id) if scope["allergies"] else []
    meds = (db.query(Medicine).filter_by(patient_id=profile.id, status="active").order_by(Medicine.created_at.desc()).all()
            if scope["medicines"] else [])
    visits = (db.query(Visit).filter_by(patient_id=profile.id).order_by(Visit.visit_date.desc(), Visit.created_at.desc()).limit(5).all()
              if scope["visits"] else [])
    abnormal = []
    repeated_tests = []
    if scope["bloodHighlights"]:
        all_reports = db.query(Report).filter_by(patient_id=profile.id).order_by(Report.report_date.desc()).all()
        repeated_tests = clash.find_repeated_reports(all_reports, window_days=90)
        for r in all_reports:
            for v in (r.extracted_values or []):
                if v.get("status") in ("High", "Low"):
                    abnormal.append({"reportTitle": r.title, "reportDate": r.report_date.isoformat(), "hospital": r.hospital_name,
                                     "name": v["name"], "value": v["value"], "unit": v.get("unit", ""),
                                     "normalRange": v.get("normalRange", ""), "status": v["status"]})
        abnormal = abnormal[:12]

    clash_warnings = [warning_out(w) for w in unacked_warnings(db, profile.id)]

    lines: list[tuple[str, str]] = [(f'Reason for this visit: "{reason}".', "request")]
    if scope["allergies"]:
        lines.append(("Recorded allergies: " + ", ".join(f"{a.name} ({a.severity})" for a in allergies) + "." if allergies
                      else "No allergies recorded.", "database"))
    if scope["medicines"]:
        lines.append(("Currently active medicines: " + ", ".join(f"{m.name} ({m.dose})" if m.dose else m.name for m in meds) + "."
                      if meds else "No active medicines recorded.", "database"))
    if clash_warnings:
        cw = clash_warnings[0]
        lines.append((f"ALERT ({cw['severity'].upper()}): {cw['message_en']}", "database"))
    if abnormal:
        top = abnormal[:4]
        lines.append(("Report values outside the printed range: " + "; ".join(
            f"{a['name']} {a['value']} {a['unit']} ({a['status']}, {a['reportDate']})" for a in top) + ".", "database"))
    if repeated_tests:
        rt = repeated_tests[0]
        lines.append((f"REPEATED TEST ALERT: {rt['message_en']}", "database"))
    if visits:
        v = visits[0]
        lines.append((f"Last visit: {v.visit_date.isoformat()} at {v.hospital_name or 'a hospital'}"
                      f"{' with ' + v.doctor_name if v.doctor_name else ''} ({v.reason}).", "database"))

    # ---- memory (Geniffy + local index), filtered by what the patient chose to share ----
    rec = memory.recall(profile.id, cue or reason, "relevant")
    items = [i for i in rec["items"] if scope.get(KIND_SCOPE.get(i["kind"], "visits"))]
    rw = _words(cue or reason)
    scored = sorted(items, key=lambda i: len(rw & _words(i["text"])), reverse=True)
    picked = [i for i in scored if rw & _words(i["text"])][:3] or items[:2]
    for i in picked:
        lines.append((f"Earlier record ({i['date']}): {_body(i['text'])[:220]}", "memory"))
    full = scope["allergies"] and scope["medicines"] and scope["visits"]
    if full and rec.get("briefing"):   # free-text briefing can't be split by scope, so only when everything is shared
        lines.append(("Geniffy briefing: " + " ".join(rec["briefing"].split())[:300], "memory"))

    return {"patientId": profile.id, "patientName": profile.name, "age": profile.age, "bloodGroup": profile.blood_group,
            "reason": reason, "generatedAt": iso_z(utcnow()), "allergies": [allergy_out(a) for a in allergies],
            "currentMedicines": [medicine_out(db, m) for m in meds], "lastVisits": [visit_out(v) for v in visits],
            "abnormalHighlights": abnormal, "repeatedTestAlerts": repeated_tests, "activeWarnings": clash_warnings,
            "memoryBriefing": [t for t, _ in lines], "memoryBriefingSources": [s for _, s in lines],
            "memorySpace": rec["space"], "memory_status": rec["status"]}
