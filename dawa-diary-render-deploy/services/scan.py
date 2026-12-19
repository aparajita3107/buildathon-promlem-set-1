"""services/scan.py - prescription photo -> a DRAFT for the patient to review.

Flow: validate image (jpg/png, <=8 MB) -> strip EXIF/location (re-encode) -> vision model with a strict
JSON prompt (null instead of guessing, per-field confidence) -> Pydantic validation -> normalise names
(brand -> generic, "1-0-1"/"BD" -> morning/afternoon/night) -> return draft. Nothing becomes a medicine
until the patient confirms with POST /prescriptions/save.
"""
import base64
import io
import json
import logging
import os
import re
from datetime import date

import httpx
from fastapi import HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, ValidationError

from services import gemini_client
from services.clash import resolve

log = logging.getLogger("dawa.scan")
MAX_BYTES = 8 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 40_000_000
LOW_CONFIDENCE = 0.6

SCAN_SYSTEM = """You read photos of doctor prescriptions (India). Extract ONLY what is clearly written.
Handwriting can be unclear: if you are not sure of a field, return null for it - NEVER guess.
Return ONLY this JSON (no markdown):
{"doctor_name":str|null,"hospital_name":str|null,"date":"YYYY-MM-DD"|null,"reason":str|null,
 "medicines":[{"name":str|null,"dose":str|null,"frequency":str|null,"times":["morning"|"afternoon"|"night"]|null,
               "days":int|null,"instructions":str|null,"confidence":0..1}],
 "doctor_notes":str|null,
 "confidence":{"doctor_name":0..1,"hospital_name":0..1,"date":0..1,"reason":0..1,"doctor_notes":0..1}}
Copy the frequency exactly as written (for example "1-0-1", "BD", "TDS"). Use a low confidence for unclear writing."""


class _Med(BaseModel):
    name: str | None = None
    dose: str | None = None
    frequency: str | None = None
    times: list[str] | None = None
    days: int | None = None
    instructions: str | None = None
    confidence: float | None = None


class _Scan(BaseModel):
    doctor_name: str | None = None
    hospital_name: str | None = None
    date: str | None = None
    reason: str | None = None
    medicines: list[_Med] = []
    doctor_notes: str | None = None
    confidence: dict[str, float] = {}


_FREQ_WORDS = {"od": "m", "qd": "m", "daily": "m", "once daily": "m", "bd": "mn", "bid": "mn", "twice": "mn", "twice daily": "mn",
               "tds": "man", "tid": "man", "thrice": "man", "qid": "man", "hs": "n", "bedtime": "n", "at night": "n",
               "morning": "m", "night": "n"}


def parse_frequency(freq: str | None, times: list[str] | None = None) -> dict:
    """'1-0-1' -> morning+night, 'BD' -> morning+night, 'TDS' -> all three. Unknown -> all False (patient picks)."""
    slots = {"morning": False, "afternoon": False, "night": False}
    f = (freq or "").strip().lower()
    m = re.fullmatch(r"(\d)\s*[-–]\s*(\d)\s*[-–]\s*(\d)(?:\s*[-–]\s*\d)?", f)
    if m:
        slots = {k: int(v) > 0 for k, v in zip(("morning", "afternoon", "night"), m.groups())}
    elif f in _FREQ_WORDS:
        code = _FREQ_WORDS[f]
        slots = {"morning": "m" in code, "afternoon": "a" in code, "night": "n" in code}
    if not any(slots.values()) and times:
        slots = {s: s in times for s in slots}
    return slots


def clean_image(raw: bytes) -> bytes:
    """Validate type/size and re-encode as JPEG WITHOUT metadata (removes EXIF / GPS location)."""
    if not raw:
        raise HTTPException(422, "No image received")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Image is larger than 8 MB")
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ("JPEG", "PNG"):
            raise HTTPException(415, "Only JPG or PNG images are allowed")
        img = ImageOps.exif_transpose(img).convert("RGB")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(415, "This file is not a readable image")
    img.thumbnail((1800, 1800))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)       # no exif= argument -> metadata is dropped
    return buf.getvalue()


def _ask_vision(jpeg: bytes):
    if gemini_client.gemini_api_key():
        try:
            text = gemini_client.gemini_generate_text(
                system_prompt=SCAN_SYSTEM,
                user_text="Extract this prescription as the JSON described.",
                image_jpeg=jpeg,
                temperature=0,
                max_output_tokens=1500,
                timeout=float(os.getenv("SCAN_TIMEOUT_SECONDS", "25")),
            )
            if text:
                return _Scan.model_validate(json.loads(text[text.index("{"): text.rindex("}") + 1]))
        except (httpx.HTTPError, ValueError, ValidationError, KeyError) as e:
            log.warning("prescription gemini scan failed: %s", type(e).__name__)
            raise HTTPException(502, "Could not read the prescription. Please try a clearer photo.")

    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key or key.startswith("your_"):      # empty or still the .env.example placeholder
        return None
    try:
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=float(os.getenv("SCAN_TIMEOUT_SECONDS", "25")),
                       headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                       json={"model": os.getenv("ANTHROPIC_VISION_MODEL", "claude-sonnet-5-5"), "max_tokens": 1500,
                             "temperature": 0, "system": SCAN_SYSTEM,
                             "messages": [{"role": "user", "content": [
                                 {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                              "data": base64.b64encode(jpeg).decode()}},
                                 {"type": "text", "text": "Extract this prescription as the JSON described."}]}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return _Scan.model_validate(json.loads(text[text.index("{"): text.rindex("}") + 1]))
    except (httpx.HTTPError, ValueError, ValidationError, KeyError) as e:
        log.warning("vision scan failed: %s", type(e).__name__)
        raise HTTPException(502, "Could not read the prescription. Please try a clearer photo.")


def sample_prescription() -> dict:
    """The same sample as the frontend demo (Amoxicillin + Paracetamol). Only used when DEMO_MODE=true."""
    return {"doctorName": "Dr. Anirban Sen", "hospitalName": "City Care Hospital, Kolkata", "date": date.today().isoformat(),
            "reason": "Throat pain & mild fever", "doctorNotes": "Drink warm water, take medicines after meals. Review in 5 days.",
            "medicines": [{"name": "Amoxicillin 250mg", "dose": "1 capsule after food", "morning": True, "afternoon": False, "night": True, "days": 5},
                          {"name": "Paracetamol 500mg", "dose": "1 tablet if fever", "morning": True, "afternoon": True, "night": True, "days": 3}],
            "scanConfidence": 1.0, "lowConfidenceFields": [], "source": "demo_sample"}


def normalise_name(name: str) -> str:
    gens = resolve(name)
    if gens and not any(g in name.lower() for g in gens):          # a brand: show the generic too
        return f"{name} ({' + '.join(g.title() for g in gens)})"
    return name


def to_draft(scan: _Scan) -> dict:
    low, meds = [], []
    for k in ("doctor_name", "hospital_name", "date", "reason", "doctor_notes"):
        c = scan.confidence.get(k)
        if getattr(scan, k) is not None and c is not None and c < LOW_CONFIDENCE:
            low.append(k)
    for i, m in enumerate(scan.medicines):
        if not (m.name or "").strip():
            continue
        slots = parse_frequency(m.frequency, m.times)
        if m.confidence is not None and m.confidence < LOW_CONFIDENCE:
            low.append(f"medicines[{len(meds)}].name")
        if not any(slots.values()):
            low.append(f"medicines[{len(meds)}].frequency")
        meds.append({"name": normalise_name(m.name.strip()), "dose": (m.dose or m.instructions or "").strip(),
                     **slots, "days": m.days if m.days and 1 <= m.days <= 365 else 5})
    confs = [c for c in scan.confidence.values()] + [m.confidence for m in scan.medicines if m.confidence is not None]
    try:
        d = date.fromisoformat((scan.date or "")[:10]).isoformat()
    except ValueError:
        d = ""
    return {"doctorName": scan.doctor_name or "", "hospitalName": scan.hospital_name or "", "date": d,
            "reason": scan.reason or "", "doctorNotes": scan.doctor_notes or "", "medicines": meds,
            "scanConfidence": round(sum(confs) / len(confs), 2) if confs else None, "lowConfidenceFields": low,
            "source": "vision_model"}


def scan_bytes(jpeg: bytes) -> dict:
    scan = _ask_vision(jpeg)
    if scan is None:
        raise HTTPException(503, "Prescription scanning is not configured (missing ANTHROPIC_API_KEY).")
    return to_draft(scan)


# --------------------------------------------------------------------------
# Lab report photo extraction (stretch goal)
# --------------------------------------------------------------------------
REPORT_SCAN_SYSTEM = """You read photos of medical lab / blood test reports (India). Extract ONLY what is clearly printed or written.
If you are not sure of a field, return null - NEVER guess.
Return ONLY this JSON (no markdown):
{"type":"Blood Test"|"X-Ray"|"Scan"|"Other","title":str|null,"hospital":str|null,"date":"YYYY-MM-DD"|null,
 "notes":str|null,
 "values":[{"name":str,"value":str,"unit":str|null,"normalRange":str|null,"status":"Normal"|"High"|"Low"}]}"""


class _ReportValue(BaseModel):
    name: str
    value: str
    unit: str | None = None
    normalRange: str | None = None
    status: str = "Normal"


class _ReportScan(BaseModel):
    type: str = "Blood Test"
    title: str | None = None
    hospital: str | None = None
    date: str | None = None
    notes: str | None = None
    values: list[_ReportValue] = []


def sample_report() -> dict:
    """Demo lab report sample used when DEMO_MODE=true and no image is uploaded."""
    return {
        "type": "Blood Test",
        "title": "CBC Blood Test",
        "hospital": "NRS Medical College, Kolkata",
        "date": date.today().isoformat(),
        "notes": "Demo lab report extraction (test data only).",
        "values": [
            {"name": "Hemoglobin", "value": "11.2", "unit": "g/dL", "normalRange": "12.0 - 15.5", "status": "Low"},
            {"name": "WBC Count", "value": "11400", "unit": "/cumm", "normalRange": "4000 - 11000", "status": "High"},
            {"name": "Platelets", "value": "225000", "unit": "/cumm", "normalRange": "150000 - 450000", "status": "Normal"},
        ],
        "source": "demo_sample",
    }


def _ask_report_vision(jpeg: bytes):
    if gemini_client.gemini_api_key():
        try:
            text = gemini_client.gemini_generate_text(
                system_prompt=REPORT_SCAN_SYSTEM,
                user_text="Extract this lab report as the JSON described.",
                image_jpeg=jpeg,
                temperature=0,
                max_output_tokens=1500,
                timeout=float(os.getenv("SCAN_TIMEOUT_SECONDS", "25")),
            )
            if text:
                return _ReportScan.model_validate(json.loads(text[text.index("{"): text.rindex("}") + 1]))
        except (httpx.HTTPError, ValueError, ValidationError, KeyError) as e:
            log.warning("report gemini scan failed: %s", type(e).__name__)
            raise HTTPException(502, "Could not read the lab report. Please try a clearer photo.")

    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key or key.startswith("your_"):
        return None
    try:
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            timeout=float(os.getenv("SCAN_TIMEOUT_SECONDS", "25")),
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={
                "model": os.getenv("ANTHROPIC_VISION_MODEL", "claude-sonnet-5-5"),
                "max_tokens": 1500,
                "temperature": 0,
                "system": REPORT_SCAN_SYSTEM,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}},
                        {"type": "text", "text": "Extract this lab report as the JSON described."},
                    ],
                }],
            },
        )
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return _ReportScan.model_validate(json.loads(text[text.index("{"): text.rindex("}") + 1]))
    except (httpx.HTTPError, ValueError, ValidationError, KeyError) as e:
        log.warning("report vision scan failed: %s", type(e).__name__)
        raise HTTPException(502, "Could not read the lab report. Please try a clearer photo.")


def scan_report_bytes(jpeg: bytes) -> dict:
    parsed = _ask_report_vision(jpeg)
    if parsed is None:
        raise HTTPException(503, "Lab report scanning is not configured (missing ANTHROPIC_API_KEY).")
    valid_types = {"Blood Test", "X-Ray", "Scan", "Other"}
    valid_status = {"Normal", "High", "Low"}
    try:
        d = date.fromisoformat((parsed.date or "")[:10]).isoformat()
    except ValueError:
        d = date.today().isoformat()
    values = [
        {
            "name": v.name.strip()[:120],
            "value": v.value.strip()[:40],
            "unit": (v.unit or "").strip()[:30],
            "normalRange": (v.normalRange or "").strip()[:60],
            "status": v.status if v.status in valid_status else "Normal",
        }
        for v in parsed.values
        if v.name.strip() and v.value.strip()
    ]
    return {
        "type": parsed.type if parsed.type in valid_types else "Blood Test",
        "title": (parsed.title or "Lab Report").strip()[:200],
        "hospital": (parsed.hospital or "").strip()[:200],
        "date": d,
        "notes": (parsed.notes or "").strip()[:2000] or None,
        "values": values,
        "source": "vision_model",
    }
