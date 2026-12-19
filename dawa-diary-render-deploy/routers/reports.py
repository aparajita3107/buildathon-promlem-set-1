from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from sqlalchemy.orm import Session

from auth import current_user, demo_mode, owned_profile, rate_limit
from db import get_db
from models import Report, new_id
from routers._common import remember_safe
from schemas import ReportIn
from services import clash, scan
from services.shape import parse_date, report_out

router = APIRouter(tags=["reports"])


@router.post("/reports/scan")
def scan_report(
    image: UploadFile | None = File(default=None),
    x_patient_id: str | None = Header(default=None),
    user=Depends(current_user),
    db: Session = Depends(get_db),
    _=Depends(rate_limit("report_scan", 20, 60)),
):
    """Stretch goal: extract structured values from a lab report photo (or demo sample in DEMO_MODE)."""
    owned_profile(db, user, x_patient_id)
    if image is None:
        if not demo_mode():
            raise HTTPException(422, "No image received")
        return scan.sample_report()
    jpeg = scan.clean_image(image.file.read(scan.MAX_BYTES + 1))
    return scan.scan_report_bytes(jpeg)


@router.get("/patients/{pid}/reports")
def list_reports(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    return [report_out(r) for r in db.query(Report).filter_by(patient_id=pid).order_by(Report.report_date.desc(), Report.created_at.desc())]


@router.get("/patients/{pid}/reports/repeated")
def repeated_reports(pid: str, window_days: int = 90, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    rows = db.query(Report).filter_by(patient_id=pid).order_by(Report.report_date.desc()).all()
    return {"alerts": clash.find_repeated_reports(rows, window_days=max(1, min(window_days, 365)))}


@router.post("/patients/{pid}/reports")
def add_report(pid: str, body: ReportIn, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    when = parse_date(body.date)
    if when is None:
        raise HTTPException(422, "date must be YYYY-MM-DD")

    existing = db.query(Report).filter_by(patient_id=pid).order_by(Report.report_date.desc()).all()
    vals = [v.model_dump() for v in body.values]
    repeated = clash.check_repeated_tests(body.title, vals, existing, ref_date=when, window_days=90)

    r = Report(
        id=new_id("rep"),
        patient_id=pid,
        type=body.type,
        title=body.title,
        hospital_name=body.hospital,
        report_date=when,
        image_url=body.imageUrl,
        notes=body.notes,
        extracted_values=vals,
    )
    db.add(r)
    db.commit()

    # Save lab / blood test to the patient's Geniffy memory space.
    parts = [f"{r.type} report '{r.title}' on {when.isoformat()} at {r.hospital_name or 'a hospital'}."]
    if vals:
        summary_vals = "; ".join(
            f"{v['name']}: {v['value']} {v.get('unit', '')}".strip() + (f" ({v['status']})" if v.get("status") in ("High", "Low") else "")
            for v in vals[:8]
        )
        parts.append(f"Results: {summary_vals}.")
    if r.notes:
        parts.append(f"Notes: {r.notes[:300]}")
    mem_res = remember_safe(pid, " ".join(parts), "lab_test")

    out = report_out(r)
    out["memory_status"] = mem_res["status"]
    out["repeatedTestWarnings"] = repeated
    return out
