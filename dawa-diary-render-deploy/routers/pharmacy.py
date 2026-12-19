"""Pharmacy refill request. SIMULATED: no real order or message is sent."""
import json
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth import current_user, owned_profile
from db import get_db
from models import Medicine, PharmacyOrder, new_id
from schemas import OrderIn

router = APIRouter(tags=["pharmacy"])
_PHARMACIES = json.loads((Path(__file__).parent.parent / "data" / "pharmacies.json").read_text(encoding="utf-8"))["pharmacies"]


@router.get("/pharmacies/nearby")
def nearby(lat: float | None = None, lng: float | None = None, user=Depends(current_user)):
    """Test pharmacies with fixed distances (the app sends no location; lat/lng are accepted but not used yet)."""
    return _PHARMACIES


@router.post("/pharmacy/order-request")
def order_request(body: OrderIn, user=Depends(current_user), db: Session = Depends(get_db)):
    p = owned_profile(db, user, body.patient_id)
    ph = next((x for x in _PHARMACIES if x["id"] == body.pharmacy_id), None)
    if ph is None:
        raise HTTPException(422, "Unknown pharmacy")
    active = {m.name.lower(): m.name for m in db.query(Medicine).filter_by(patient_id=p.id, status="active")}
    chosen = [active[n.lower()] for n in body.medicines if n.lower() in active]      # only medicines the patient really has
    if not chosen:
        raise HTTPException(422, "None of these are active medicines for this patient")
    o = PharmacyOrder(id=new_id("ord"), patient_id=p.id, pharmacy_id=ph["id"], pharmacy_name=ph["name"], medicines=chosen)
    db.add(o)
    db.commit()
    msg = "Refill request (demo): " + ", ".join(chosen)            # no patient name in the message
    digits = re.sub(r"\D", "", ph["phone"])
    return {"orderId": o.id, "status": o.status, "pharmacyName": ph["name"], "simulated": True,
            "whatsappLink": f"https://wa.me/{digits}?text={quote(msg)}", "callLink": f"tel:+{digits}"}
