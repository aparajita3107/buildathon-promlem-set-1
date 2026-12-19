"""Shared helper: save to memory without ever breaking the request."""
import logging

import memory

log = logging.getLogger("dawa.router")


def remember_safe(patient_id, text, kind, replaces=None):
    """Returns {"status": "ok"|"degraded", "ref_id": int|None}. Never raises, never logs content."""
    try:
        return memory.remember(patient_id, text, kind, replaces=replaces)
    except LookupError:                       # the old memory was already forgotten: just save the new truth
        try:
            return memory.remember(patient_id, text, kind)
        except Exception as e:
            log.warning("remember failed: %s", type(e).__name__)
    except Exception as e:
        log.warning("remember failed: %s", type(e).__name__)
    return {"status": "degraded", "ref_id": None}
