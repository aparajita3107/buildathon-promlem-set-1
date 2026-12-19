"""test_memory.py - run with:  python -m pytest -q test_memory.py

Unit tests use a FAKE Geniffy SDK client (no internet, no real key).
The last test hits the REAL Geniffy API only when RUN_LIVE_GENIFFY=1:
save a test note -> sources.wait(source.id) -> verify briefing() finds it -> forget_space().
"""
import logging
import os
import tempfile
from types import SimpleNamespace

# Must be set BEFORE importing memory/db (they read the environment at import time).
# When RUN_LIVE_GENIFFY=1, load the real .env instead of dummy unit-test values.
if os.getenv("RUN_LIVE_GENIFFY") == "1":
    from dotenv import load_dotenv
    load_dotenv()
else:
    os.environ["GENIFFY_API_KEY"] = os.environ.get("GENIFFY_API_KEY", "test_key_for_unit_tests")
    os.environ["GENIFFY_BASE_URL"] = "http://127.0.0.1:9"
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"

import pytest
from geniffy import GeniffyError
from sqlalchemy import func, select

import db
import memory
import models
from db import Base, SessionLocal

Visit = models.Visit


def _visit(pid):
    from datetime import date
    return Visit(id=f"vis-{pid}", patient_id=pid, visit_date=date.today(), reason="fever")


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


class FakeSpace:
    def __init__(self, parent, name):
        self.parent = parent
        self.name = name
        self.memories = self
        self.sources = self

    def _fail_if_down(self):
        if self.parent.down:
            raise GeniffyError("network down", status=503, code="unavailable", request_id="req-test-123")

    def add(self, text=None, *, url=None, messages=None, title=None, external_id=None, labels=None, timezone=None, **kw):
        self._fail_if_down()
        self.parent.n += 1
        sid = f"src_{self.parent.n}"
        content = text or (messages[0]["content"] if messages else "")
        self.parent.calls.append(("memories.add", self.name, {"content": content, "external_id": external_id, "labels": labels, "messages": messages}))
        self.parent.stored[self.parent.n] = (self.name, sid, content)
        return SimpleNamespace(id=sid)

    def list(self, **kw):
        self._fail_if_down()
        mems = [
            SimpleNamespace(id=mid, text=txt, source=SimpleNamespace(id=sid))
            for mid, (sp, sid, txt) in self.parent.stored.items()
            if sp == self.name
        ]
        return SimpleNamespace(memories=mems)

    def correct(self, memory_id, text):
        self._fail_if_down()
        self.parent.calls.append(("memories.correct", self.name, {"memory_id": memory_id, "text": text}))
        return {"ok": True}

    def delete(self, memory_id=None, *, source_id=None, external_id=None):
        self._fail_if_down()
        self.parent.calls.append(("delete", self.name, {"memory_id": memory_id, "source_id": source_id}))

    def briefing(self, *, cue="", budget_chars=6000, **kw):
        self._fail_if_down()
        self.parent.calls.append(("briefing", self.name, {"cue": cue, "budget_chars": budget_chars}))
        items = [txt for sp, _, txt in self.parent.stored.values() if sp == self.name]
        return " | ".join(items)

    def context(self, question, **kw):
        self._fail_if_down()
        self.parent.calls.append(("context", self.name, {"question": question}))
        items = [txt for sp, _, txt in self.parent.stored.values() if sp == self.name]
        return "Context: " + " | ".join(items) if items else ""


class FakeGeniffyClient:
    def __init__(self):
        self.calls = []
        self.stored = {}
        self.n = 0
        self.down = False

    def space(self, name):
        return FakeSpace(self, name)

    def forget_space(self, name):
        self._fail_if_down()
        self.calls.append(("forget_space", name, {}))
        self.stored = {k: v for k, v in self.stored.items() if v[0] != name}
        return {"forgotten": True}

    def _fail_if_down(self):
        if self.down:
            raise GeniffyError("network down", status=503, code="unavailable", request_id="req-forget-999")


@pytest.fixture
def geniffy(monkeypatch):
    fake = FakeGeniffyClient()
    monkeypatch.setattr(memory, "_client", fake)
    return fake


def test_space_for_and_validation():
    assert memory.space_for("mummy01") == "user_mummy01"
    for bad in ["", "a b", "../etc", "x" * 65, None]:
        with pytest.raises(ValueError):
            memory.space_for(bad)


def test_scrub_removes_private_numbers():
    out = memory._scrub("Aadhaar 1234 5678 9012, call 9876543210, a@b.com\nAddress: 12 Park St")
    assert "1234" not in out and "9876543210" not in out and "a@b.com" not in out
    assert "Park St" not in out


def test_remember_saves_locally_and_in_patient_space(geniffy):
    r = memory.remember("mummy01", "Fever 3 days, SSKM Hospital, Dr. Sen. Phone 9876543210", "visit")
    assert r["status"] == "ok" and r["source_id"] == "src_1"
    op, space, args = geniffy.calls[0]
    assert op == "memories.add" and space == "user_mummy01"
    assert args["messages"][0]["role"] == "user"
    assert "9876543210" not in args["content"]
    rec = memory.recall("mummy01", "fever again")
    assert rec["items"][0]["kind"] == "visit"
    assert "SSKM Hospital" in (rec["briefing"] or "")


def test_patients_never_mix(geniffy):
    memory.remember("papa01", "Sugar high", "note")
    assert memory.recall("mummy01", "sugar")["items"] == []


def test_degraded_when_geniffy_down_logs_request_id(geniffy, caplog):
    geniffy.down = True
    with caplog.at_level(logging.WARNING, logger="dawa.memory"):
        r = memory.remember("mummy01", "SecretFeverNote, Dr. Sen", "visit")
    assert r["status"] == "degraded"
    assert "X-Request-ID=req-test-123" in caplog.text
    assert "SecretFeverNote" not in caplog.text
    rec = memory.recall("mummy01", "fever again")
    assert rec["status"] == "degraded" and len(rec["items"]) == 1


def test_correct_replaces_old_truth(geniffy):
    old = memory.remember("papa01", "Metformin 500mg started", "medicine")["ref_id"]
    memory.remember("papa01", "Metformin changed from 500mg to 1000mg by Dr. X", "correction", replaces=old)
    assert any(c[0] == "memories.correct" and c[2]["memory_id"] == 1 for c in geniffy.calls)
    texts = [i["text"] for i in memory.recall("papa01", "", mode="context")["items"]]
    assert len(texts) == 1 and "1000mg" in texts[0]
    assert any(c[0] == "context" and c[1] == "user_papa01" for c in geniffy.calls)


def test_replace_other_patients_memory_is_refused(geniffy):
    old = memory.remember("papa01", "Metformin 500mg", "medicine")["ref_id"]
    with pytest.raises(LookupError):
        memory.remember("mummy01", "x", "correction", replaces=old)


def test_forget_me_calls_forget_space_and_needs_confirm(geniffy):
    memory.remember("mummy01", "Fever", "visit")
    with SessionLocal() as s:
        s.add(_visit("mummy01"))
        s.commit()
    with pytest.raises(ValueError):
        memory.forget("mummy01")
    res = memory.forget("mummy01", confirm=True, erase_records=True)
    assert res["status"] == "ok" and res["remote_deleted"] == 1
    assert geniffy.calls[-1] == ("forget_space", "user_mummy01", {})
    assert memory.recall("mummy01", "", mode="context")["items"] == []
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(Visit)) == 0
        audit = s.scalars(select(models.AuditLog)).all()
        assert audit[-1].action == "forget_me" and not hasattr(audit[-1], "text")


def test_forget_me_default_keeps_records_but_clears_memory(geniffy):
    memory.remember("mummy01", "Fever", "visit")
    with SessionLocal() as s:
        s.add(_visit("mummy01"))
        s.commit()
    memory.forget("mummy01", confirm=True)
    assert memory.recall("mummy01", "", mode="context_i18n")["items"] == []
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(Visit)) == 1


def test_context_i18n_calls_geniffy_context_and_shape(geniffy):
    memory.remember("papa01", "Visit 2026-12-10 at SSKM, Dr. Sen. Reason: fever", "visit")
    rec = memory.recall("papa01", "", mode="context_i18n")
    it = rec["items"][0]
    assert set(it) == {"id", "category", "summary_en", "summary_hi", "summary_bn", "updatedAt"}
    assert it["category"] == "Care Continuity" and isinstance(it["id"], str)
    assert it["summary_en"].startswith("Hospital visit: Visit 2026-12-10") and "recorded" not in it["summary_en"]
    assert it["summary_hi"].startswith("अस्पताल का दौरा:") and it["summary_bn"].startswith("হাসপাতাল ভিজিট:")
    assert rec["context"] and "SSKM" in rec["context"]


def test_forget_me_when_geniffy_down_keeps_no_medical_text(geniffy):
    memory.remember("mummy01", "Fever", "visit")
    geniffy.down = True
    res = memory.forget("mummy01", confirm=True)
    assert res["status"] == "degraded" and res["remote_pending"] == 1
    with SessionLocal() as s:
        row = s.scalars(select(models.MemoryRef)).one()
        assert row.text == "" and row.pending_forget
    assert memory.recall("mummy01", "", mode="context")["items"] == []


def test_forget_single_item(geniffy):
    a = memory.remember("papa01", "A", "note")["ref_id"]
    memory.remember("papa01", "B", "note")
    memory.forget("papa01", memory_id=a)
    assert len(memory.recall("papa01", "", mode="context")["items"]) == 1
    assert any(c[0] == "delete" and c[2]["source_id"] == "src_1" for c in geniffy.calls)


def test_only_four_public_functions():
    public = [
        n for n, v in vars(memory).items()
        if callable(v) and not n.startswith("_") and getattr(v, "__module__", "") == "memory"
    ]
    assert sorted(public) == ["forget", "recall", "remember", "space_for"]


@pytest.mark.skipif(os.getenv("RUN_LIVE_GENIFFY") != "1", reason="set RUN_LIVE_GENIFFY=1 to hit real Geniffy")
def test_live_geniffy_roundtrip():
    """Write a test note -> sources.wait() -> verify briefing() finds it -> forget_space()."""
    space_name = "user_buildathon_livecheck"
    mem = memory._client.space(space_name)
    try:
        src = mem.memories.add(
            messages=[{"role": "user", "content": "TEST DATA ONLY: Patient has a severe Penicillin allergy recorded at SSKM Hospital."}],
            title="live roundtrip check",
            timezone="Asia/Kolkata",
        )
        mem.sources.wait(src.id, timeout=90)
        brief = mem.briefing(cue="antibiotic allergy check")
        assert brief and "penicillin" in brief.lower(), f"Expected Penicillin in briefing, got: {brief!r}"
    finally:
        memory._client.forget_space(space_name)
