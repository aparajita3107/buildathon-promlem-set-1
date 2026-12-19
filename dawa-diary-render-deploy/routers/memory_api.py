"""'What do you remember?' and 'Forget Me'. (File is not called memory.py to avoid clashing with the memory module.)"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

import memory
from auth import current_user, owned_profile
from db import get_db

router = APIRouter(tags=["memory"])


@router.get("/memory/{pid}/context")
def memory_context(pid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    owned_profile(db, user, pid)
    rec = memory.recall(pid, "", mode="context_i18n")
    return {
        "patientId": pid,
        "space": rec["space"],
        "context": rec.get("context"),
        "items": rec["items"],
        "memory_status": rec["status"],
    }


@router.delete("/memory/{pid}")
def forget_me(pid: str, erase_records: bool = False, user=Depends(current_user), db: Session = Depends(get_db)):
    """Forget Me = erase all remembered health context (Geniffy + local memory index).
    Visits, medicines and allergies are KEPT unless ?erase_records=true (the app never sends it)."""
    owned_profile(db, user, pid)
    res = memory.forget(pid, confirm=True, actor=f"user:{user.id}", erase_records=erase_records)
    return {"cleared": True, "memory_status": res["status"], **{k: v for k, v in res.items() if k != "status"}}
