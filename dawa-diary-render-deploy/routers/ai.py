from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

import memory
from auth import current_user, owned_profile, rate_limit
from db import get_db
from schemas import ExplainIn
from services.ai_explain import explain

router = APIRouter(tags=["ai"])


@router.post("/ai/explain")
def ai_explain(
    body: ExplainIn,
    user=Depends(current_user),
    db: Session = Depends(get_db),
    _=Depends(rate_limit("explain", 30, 60)),
):
    mem_text, mem_status = None, None
    if body.patient_id:
        owned_profile(db, user, body.patient_id)
        rec = memory.recall(body.patient_id, body.name, mode="relevant")
        mem_status = rec["status"]
        parts = []
        if rec.get("briefing"):
            parts.append(rec["briefing"])
        elif rec.get("items"):
            parts.extend(i["text"] for i in rec["items"][:5])
        mem_text = "\n".join(parts).strip() or "Nothing is known about this user yet."
    return explain(body.model_dump(), memory_context=mem_text, memory_status=mem_status)
