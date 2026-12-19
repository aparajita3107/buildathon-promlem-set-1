"""tests/test_med_photo.py - additive tests for POST /medicines/identify-photo."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import db
import main
from db import Base
from services import med_photo

H = {"Authorization": "Bearer demo-patient-bearer-token-2026"}
OTHER = {"Authorization": "Bearer demo-patient-token-4242"}
PAPA = {**H, "X-Patient-Id": "pat-papa"}


@pytest.fixture
def client():
    Base.metadata.drop_all(db.engine)
    with TestClient(main.app) as c:
        yield c


def _sample_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(240, 248, 255)).save(buf, "JPEG")
    return buf.getvalue()


def test_med_photo_demo_clash_and_isolation(client):
    # 1. Cross-user isolation -> 403
    assert client.post("/medicines/identify-photo", headers={**OTHER, "X-Patient-Id": "pat-papa"}, data={"x": "y"}).status_code == 403

    # 2. Demo sample on Papa (who has seeded Penicillin allergy) flags Amoxicillin clash
    r = client.post("/medicines/identify-photo", headers=PAPA, data={"x": "demo"})
    assert r.status_code == 200
    d = r.json()
    assert d["identified"] is True and d["source"] == "demo_sample"
    assert d["name"] == "Amoxicillin 250mg"
    assert d["what_it_is_en"] and d["what_it_is_bn"] and d["how_to_use_en"] and d["how_to_use_bn"]
    assert d["disclaimer"]["en"] and d["disclaimer"]["bn"]
    assert any(w["type"] == "allergy_clash" and w["relatedTo"] == "Penicillin" for w in d["warnings"])


def test_med_photo_requires_key_for_real_upload_and_supports_vision_mock(client, monkeypatch):
    jpg = _sample_jpeg()

    # Without GEMINI_API_KEY / ANTHROPIC_API_KEY -> 503
    r503 = client.post("/medicines/identify-photo", headers=PAPA, files={"image": ("med.jpg", jpg, "image/jpeg")})
    assert r503.status_code == 503

    # With mocked vision model -> returns identified medicine, guidance & disclaimers
    parsed = med_photo._MedPhotoOut(
        identified=True,
        name="Metformin 500mg",
        generic="Metformin",
        strength="500mg",
        form="tablet",
        confidence=0.95,
        what_it_is_en="Generally used to help manage blood sugar levels.",
        what_it_is_bn="সাধারণত রক্তে শর্করার মাত্রা নিয়ন্ত্রণে ব্যবহৃত হয়।",
        how_to_use_en="Usually taken with meals. Follow your doctor's prescribed dose.",
        how_to_use_bn="সাধারণত খাবারের সাথে নেওয়া হয়। ডাক্তারের নির্দেশিত ডোজ অনুসরণ করুন।",
    )
    monkeypatch.setattr(med_photo, "_ask_vision", lambda jpeg, memory_context=None: parsed)
    rok = client.post("/medicines/identify-photo", headers=PAPA, files={"image": ("med.jpg", jpg, "image/jpeg")})
    assert rok.status_code == 200
    rd = rok.json()
    assert rd["source"] == "vision_model" and rd["name"] == "Metformin 500mg"
    assert rd["what_it_is_bn"] and rd["how_to_use_bn"] and rd["disclaimer"]["en"]
    # Papa is already taking Metformin 500mg -> deterministic duplicate therapy check catches it
    assert any(w["type"] == "duplicate_therapy" for w in rd["warnings"])
