"""memory.py - the ONLY file in the project that talks to Geniffy (server-side only).

Uses the official `geniffy` Python SDK with one shared client per process and one
isolated memory space per patient: `client.space(f"user_{patient_id}")`.

Exactly 4 public functions (everything else starts with "_"):
    space_for(patient_id)                       -> "user_<id>"
    recall(patient_id, reason, mode)            -> briefing() / context() (+ local fallback index)
    remember(patient_id, text, kind, replaces)  -> memories.add() / memories.correct()
    forget(patient_id, memory_id, confirm)      -> delete one item or client.forget_space()

Safety rules enforced here:
  * GENIFFY_API_KEY is read from the environment only. Never logged or sent to any browser.
  * Logs contain event names, status codes, and Geniffy X-Request-ID only - never medical text.
  * Aadhaar numbers, phone numbers, emails and "Address:" lines are scrubbed before saving.
  * If Geniffy is unreachable or the key is invalid, we never crash: we answer from our local
    SQLite index and return status="degraded".
"""
import logging
import os
import re
from datetime import datetime, timezone

from dotenv import load_dotenv
from geniffy import Geniffy, GeniffyError
from sqlalchemy import delete, select

from db import Base, SessionLocal
from models import AuditLog, MemoryRef

load_dotenv()
log = logging.getLogger("dawa.memory")
logging.getLogger("httpx").setLevel(logging.WARNING)  # never log request details

# --------------------------------------------------------------------------
# Startup check: read key strictly from environment (server side only).
# --------------------------------------------------------------------------
_KEY = os.getenv("GENIFFY_API_KEY", "").strip()
if not _KEY or _KEY.startswith("your_"):
    raise RuntimeError(
        "GENIFFY_API_KEY is missing. Copy .env.example to .env and put your real "
        "Geniffy key there. The key must stay on the server only."
    )

_BASE_URL = os.getenv("GENIFFY_BASE_URL", "").strip() or None
_TIMEOUT = float(os.getenv("GENIFFY_TIMEOUT_SECONDS", "8"))

# One shared Geniffy client per process. Never call memory methods on `_client`
# directly — always scope through `_client.space(space_for(patient_id))`.
_client = Geniffy(api_key=_KEY, base_url=_BASE_URL, timeout=_TIMEOUT, max_retries=1)

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_KINDS = {"visit", "medicine", "allergy", "lab_test", "correction", "note"}
_KEEP_TABLES = {"family_profiles", "users", "audit_log", "memory_refs"}  # not erased by Forget Me
_DEFAULT_EMPTY = "Nothing is known about this user yet."
_CONTEXT_QUESTION = (
    "Summarize everything remembered about this patient's hospital visits, "
    "diagnoses, active and stopped medicines, dose changes, allergies, and lab/blood tests."
)


# --------------------------------------------------------------------------
# Private helpers
# --------------------------------------------------------------------------
_SCRUB = [
    (re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"), "[removed]"),                 # Aadhaar-like (12 digits)
    (re.compile(r"(?:\+?91[\s-]?)?\b[6-9]\d{9}\b"), "[removed]"),            # Indian mobile number
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[removed]"),                   # email
    (re.compile(r"(?im)^\s*address\s*:.*$"), ""),                            # "Address: ..." lines
]


def _scrub(text: str) -> str:
    for pattern, repl in _SCRUB:
        text = pattern.sub(repl, text)
    return text.strip()


def _check_id(patient_id: str) -> str:
    if not isinstance(patient_id, str) or not _ID_RE.match(patient_id):
        raise ValueError("Invalid patient id")
    return patient_id


def _space(patient_id: str):
    """Return the isolated Geniffy space client for this patient."""
    return _client.space(space_for(patient_id))


def _log_error(op: str, exc: Exception) -> str:
    """Log error type, HTTP status, code and X-Request-ID only — NEVER medical text or keys."""
    if isinstance(exc, GeniffyError):
        rid = getattr(exc, "request_id", None) or "none"
        status = getattr(exc, "status", None)
        code = getattr(exc, "code", None) or type(exc).__name__
        log.warning("memory.%s degraded code=%s status=%s X-Request-ID=%s", op, code, status, rid)
        return str(code)
    log.warning("memory.%s degraded error=%s", op, type(exc).__name__)
    return type(exc).__name__


def _audit(db, actor: str, action: str, patient_id: str) -> None:
    db.add(AuditLog(actor=actor, action=action, patient_id=patient_id))


def _item(row) -> dict:
    return {
        "ref_id": row.id,
        "kind": row.kind,
        "text": row.text,
        "date": row.created_at.date().isoformat(),
        "outdated": row.outdated,
    }


_LABELS = {  # (English, Hindi, Bengali)
    "visit": ("Hospital visit", "अस्पताल का दौरा", "হাসপাতাল ভিজিট"),
    "medicine": ("Medicine", "दवाई", "ওষুধ"),
    "allergy": ("Allergy", "एलर्जी", "অ্যালার্জি"),
    "lab_test": ("Lab test", "जाँच रिपोर्ट", "ল্যাব টেস্ট"),
    "correction": ("Updated record", "अपडेट की गई जानकारी", "হালনাগাদ করা তথ্য"),
    "note": ("Note", "नोट", "নোট"),
}
_CATEGORY = {
    "visit": "Care Continuity",
    "medicine": "Ongoing Medicines",
    "correction": "Ongoing Medicines",
    "allergy": "Allergies",
    "lab_test": "Lab Reports",
    "note": "Notes",
}
_NOTE_RE = re.compile(r"^\[(\w+)\]\s*(.*?)\s*(?:\(recorded [\d-]+\))?$", re.S)


def _item_i18n(row) -> dict:
    """Shape used by the frontend's 'What do you remember?' screen (3 languages)."""
    m = _NOTE_RE.match(row.text or "")
    body = m.group(2) if m else (row.text or "")
    en, hi, bn = _LABELS.get(row.kind, _LABELS["note"])
    return {
        "id": str(row.id),
        "category": _CATEGORY.get(row.kind, "Notes"),
        "summary_en": f"{en}: {body}",
        "summary_hi": f"{hi}: {body}",
        "summary_bn": f"{bn}: {body}",
        "updatedAt": row.created_at.date().isoformat(),
    }


def _parse_memory_int_id(gid: str | None) -> int | None:
    """Extract numeric Geniffy memory id from 'memory:12' or '12', else None."""
    if not gid:
        return None
    m = re.fullmatch(r"(?:memory:)?(\d+)", gid.strip())
    return int(m.group(1)) if m else None


def _find_memory_id_for_source(mem, source_id: str | None) -> int | None:
    """If we stored a source.id, locate its extracted Geniffy memory id for correct()/delete()."""
    if not source_id:
        return None
    mid = _parse_memory_int_id(source_id)
    if mid is not None:
        return mid
    try:
        page = mem.memories.list(limit=50)
        for m in getattr(page, "memories", []) or []:
            src = getattr(m, "source", None)
            if src is not None and getattr(src, "id", None) == source_id:
                return int(m.id)
    except Exception as exc:
        _log_error("lookup", exc)
    return None


def _erase_local_rows(db, patient_id: str) -> None:
    """Delete this patient's history from every table (children first). Keeps profile + audit log."""
    meds = Base.metadata.tables.get("medicines")
    for t in reversed(Base.metadata.sorted_tables):
        if t.name in _KEEP_TABLES:
            continue
        if "patient_id" in t.c:
            db.execute(delete(t).where(t.c.patient_id == patient_id))
        elif "medicine_id" in t.c and meds is not None:
            db.execute(
                delete(t).where(
                    t.c.medicine_id.in_(select(meds.c.id).where(meds.c.patient_id == patient_id))
                )
            )


# --------------------------------------------------------------------------
# PUBLIC FUNCTION 1 of 4
# --------------------------------------------------------------------------
def space_for(patient_id: str) -> str:
    """Return this patient's isolated Geniffy space name, e.g. 'user_pat-papa'."""
    return f"user_{_check_id(patient_id)}"


# --------------------------------------------------------------------------
# PUBLIC FUNCTION 2 of 4
# --------------------------------------------------------------------------
def recall(patient_id: str, reason_for_visit: str = "", mode: str = "relevant") -> dict:
    """Recall what Geniffy remembers about this patient.

    mode="relevant"     -> calls mem.briefing(cue=reason_for_visit). Used by doctor summary & AI explain.
    mode="context"      -> calls mem.context(...) + mem.briefing(...). Full memory summary.
    mode="context_i18n" -> used by GET /memory/{id}/context ("What do you remember?").
                           Calls mem.context(...) when records exist and also returns the 3-language list.

    Returns {"status": "ok"|"degraded", "space", "briefing": str|None, "context": str|None, "items": [...]}.
    "items" always come from the local SQLite index so the app stays usable if Geniffy is offline.
    """
    space = space_for(patient_id)
    with SessionLocal() as db:
        rows = db.scalars(
            select(MemoryRef)
            .where(
                MemoryRef.patient_id == patient_id,
                MemoryRef.outdated.is_(False),
                MemoryRef.pending_forget.is_(False),
            )
            .order_by(MemoryRef.created_at.desc(), MemoryRef.id.desc())
            .limit(50)
        ).all()
        items = [_item(r) for r in rows]
        items_i18n = [_item_i18n(r) for r in rows]

    if mode not in ("relevant", "context", "context_i18n"):
        raise ValueError("mode must be relevant, context or context_i18n")

    if mode == "relevant":
        items = items[:10]

    status, briefing, ctx_text = "ok", None, None
    mem = _space(patient_id)

    try:
        if mode == "relevant":
            cue = _scrub((reason_for_visit or "general check-up")[:4000])
            if items:
                briefing = mem.briefing(cue=cue, budget_chars=3000) or _DEFAULT_EMPTY
        elif mode == "context":
            if items:
                ctx_text = mem.context(_scrub(reason_for_visit) or _CONTEXT_QUESTION, limit=15) or _DEFAULT_EMPTY
                briefing = mem.briefing(cue="everything remembered about this patient", budget_chars=6000) or _DEFAULT_EMPTY
        else:  # context_i18n ("What do you remember?")
            if items:
                ctx_text = mem.context(_CONTEXT_QUESTION, limit=15) or _DEFAULT_EMPTY
            return {
                "status": "ok",
                "space": space,
                "briefing": None,
                "context": ctx_text,
                "items": items_i18n,
            }
    except Exception as exc:
        status = "degraded"
        _log_error("recall", exc)
        if mode == "context_i18n":
            return {
                "status": status,
                "space": space,
                "briefing": None,
                "context": None,
                "items": items_i18n,
            }

    return {
        "status": status,
        "space": space,
        "briefing": briefing,
        "context": ctx_text,
        "items": items,
    }


# --------------------------------------------------------------------------
# PUBLIC FUNCTION 3 of 4
# --------------------------------------------------------------------------
def remember(
    patient_id: str,
    text: str,
    kind: str = "note",
    replaces: int | None = None,
    key: str | None = None,
    actor: str = "system",
) -> dict:
    """Save a patient-reported or app-recorded fact into the patient's Geniffy space.

    kind: "visit" | "medicine" | "allergy" | "lab_test" | "correction" | "note"
    replaces: ref_id of an OLD memory. Calls mem.memories.correct(memory_id, note)
              when a learned memory id exists; otherwise replaces the source via
              the same external_id so no conflicting duplicate remains.
    Only pass user actions / recorded facts — never save AI guesses.
    Returns {"status": "ok"|"degraded", "ref_id": int, "source_id": str|None}.
    """
    space_for(patient_id)  # validate
    if kind not in _KINDS:
        raise ValueError(f"kind must be one of {sorted(_KINDS)}")
    clean = _scrub(text or "")
    if not clean:
        raise ValueError("Nothing to remember")
    note = f"[{kind}] {clean} (recorded {datetime.now(timezone.utc).date().isoformat()})"

    # 1) Save locally first (resilient fallback index + stable ref_id).
    with SessionLocal() as db:
        old = None
        if replaces is not None:
            old = db.get(MemoryRef, replaces)
            if old is None or old.patient_id != patient_id:
                raise LookupError("Old memory not found for this patient")
            old.outdated = True
        row = MemoryRef(patient_id=patient_id, kind=kind, text=note)
        db.add(row)
        _audit(db, actor, "memory_correct" if old else "memory_save", patient_id)
        db.commit()
        db.refresh(row)
        row_id = row.id
        old_id = old.id if old else None
        old_geniffy_id = old.geniffy_id if old else None

    # 2) Sync to Geniffy space.
    mem = _space(patient_id)
    status, source_id = "ok", None
    try:
        if old is not None:
            target_mid = _find_memory_id_for_source(mem, old_geniffy_id)
            if target_mid is not None:
                mem.memories.correct(target_mid, note)
                source_id = old_geniffy_id
            else:
                # Source still learning (or id unlinked): update in place using external_id.
                src = mem.memories.add(
                    messages=[{"role": "user", "content": note}],
                    title=f"{kind} record",
                    external_id=f"ref-{old_id}" if old_id is not None else f"ref-{row_id}",
                    labels={"kind": kind},
                    timezone="Asia/Kolkata",
                )
                source_id = getattr(src, "id", None)
        else:
            src = mem.memories.add(
                messages=[{"role": "user", "content": note}],
                title=f"{kind} record",
                external_id=key or f"ref-{row_id}",
                labels={"kind": kind},
                timezone="Asia/Kolkata",
            )
            source_id = getattr(src, "id", None)

        if source_id:
            with SessionLocal() as db:
                db_row = db.get(MemoryRef, row_id)
                if db_row:
                    db_row.geniffy_id = str(source_id)
                    db.commit()
    except Exception as exc:
        status = "degraded"
        _log_error("remember", exc)

    return {"status": status, "ref_id": row_id, "source_id": source_id}


# --------------------------------------------------------------------------
# PUBLIC FUNCTION 4 of 4
# --------------------------------------------------------------------------
def forget(
    patient_id: str,
    memory_id: int | None = None,
    confirm: bool = False,
    actor: str = "patient",
    erase_records: bool = False,
) -> dict:
    """Forget one memory item (memory_id given) or the entire patient space ('Forget Me').

    Forget Me calls `client.forget_space(space_for(patient_id))` and requires confirm=True.
    Structured visits/medicines/allergies are kept unless erase_records=True.
    An audit entry with no medical text is always written.
    Returns {"status", "remote_deleted", "remote_pending", "remote_unlinked"}.
    """
    space = space_for(patient_id)
    mem = _space(patient_id)
    deleted = pending = unlinked = 0

    with SessionLocal() as db:
        if memory_id is not None:
            row = db.get(MemoryRef, memory_id)
            if row is None or row.patient_id != patient_id:
                raise LookupError("Memory not found for this patient")
            if not row.geniffy_id:
                unlinked += 1
                db.delete(row)
            else:
                try:
                    mid = _parse_memory_int_id(row.geniffy_id)
                    if mid is not None:
                        mem.memories.delete(mid)
                    else:
                        mem.sources.delete(source_id=row.geniffy_id)
                    deleted += 1
                    db.delete(row)
                except Exception as exc:
                    pending += 1
                    row.text, row.pending_forget, row.outdated = "", True, True
                    _log_error("forget_one", exc)
        else:
            if confirm is not True:
                raise ValueError("Forget Me needs confirm=True")
            rows = db.scalars(select(MemoryRef).where(MemoryRef.patient_id == patient_id)).all()
            remote_ok = True
            try:
                _client.forget_space(space)
            except Exception as exc:
                remote_ok = False
                _log_error("forget_space", exc)

            for row in rows:
                if not row.geniffy_id:
                    unlinked += 1
                    db.delete(row)
                elif remote_ok:
                    deleted += 1
                    db.delete(row)
                else:
                    pending += 1
                    row.text, row.pending_forget, row.outdated = "", True, True

            if erase_records:
                _erase_local_rows(db, patient_id)

        _audit(db, actor, "forget_one" if memory_id is not None else "forget_me", patient_id)
        db.commit()

    return {
        "status": "degraded" if pending else "ok",
        "remote_deleted": deleted,
        "remote_pending": pending,
        "remote_unlinked": unlinked,
    }
