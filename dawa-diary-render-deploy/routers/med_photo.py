"""routers/med_photo.py - additive endpoint for AI medicine photo identification.

POST /medicines/identify-photo
  * Checks patient ownership (403 isolation) via X-Patient-Id header
  * Recalls the patient's Geniffy <memory> context before calling the AI
  * Strips EXIF metadata from uploaded photos via existing scan.clean_image()
  * Identifies the medicine and returns what it is + general usage notes (EN/BN/HI)
  * Runs deterministic clash check against recorded allergies & active medicines
"""
from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from sqlalchemy.orm import Session

import memory
from auth import current_user, demo_mode, owned_profile, rate_limit
from db import get_db
from models import Medicine
from services import clash, med_photo, scan
from services.shape import active_allergies

router = APIRouter(tags=["medicine-photo"])


@router.post("/medicines/identify-photo")
def identify_medicine_photo(
    image: UploadFile | None = File(default=None),
    x_patient_id: str | None = Header(default=None),
    user=Depends(current_user),
    db: Session = Depends(get_db),
    _=Depends(rate_limit("med_photo", 20, 60)),
):
    profile = owned_profile(db, user, x_patient_id)

    # Recall patient context from Geniffy before the AI responds (<memory> tags).
    rec = memory.recall(profile.id, "medicine allergy check", mode="relevant")
    mem_parts = []
    if rec.get("briefing"):
        mem_parts.append(rec["briefing"])
    elif rec.get("items"):
        mem_parts.extend(i["text"] for i in rec["items"][:5])
    mem_text = "\n".join(mem_parts).strip() or "Nothing is known about this user yet."
    mem_used = mem_text != "Nothing is known about this user yet."

    if image is None:
        if not demo_mode():
            raise HTTPException(422, "No image received")
        result = med_photo.sample_medicine_identification()
    else:
        jpeg = scan.clean_image(image.file.read(scan.MAX_BYTES + 1))
        result = med_photo.identify_medicine_bytes(jpeg, memory_context=mem_text)

    # Deterministic safety check against the patient's recorded allergies & active medicines.
    warnings = []
    if result.get("identified") and result.get("name"):
        allergies = [a.name for a in active_allergies(db, profile.id)]
        active = db.query(Medicine).filter_by(patient_id=profile.id, status="active").all()
        label = result["name"]
        if result.get("generic") and result["generic"].lower() not in label.lower():
            label = f"{label} ({result['generic']})"
        warnings = clash.check_medicines(
            [{"id": "photo-med", "name": label}],
            allergies,
            [{"name": m.name} for m in active],
        )

    result["warnings"] = warnings
    result["memory_used"] = mem_used
    result["memory_status"] = rec["status"]
    return result
