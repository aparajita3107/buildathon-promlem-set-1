"""tests/test_login.py - additive tests for /auth/signup, /auth/login, /auth/me, /auth/logout."""
import pytest
from fastapi.testclient import TestClient

import db
import main
from db import Base

DEMO_H = {"Authorization": "Bearer demo-patient-bearer-token-2026"}


@pytest.fixture
def client():
    Base.metadata.drop_all(db.engine)
    with TestClient(main.app) as c:
        yield c


def test_signup_login_me_isolation_and_logout(client):
    # 1. Signup creates a new isolated user + starter profile
    r = client.post("/auth/signup", json={
        "name": "Arijit Sen",
        "email": "arijit@example.com",
        "password": "password123",
        "language": "bn",
    })
    assert r.status_code == 200
    data = r.json()
    tok1 = data["token"]
    pid = data["defaultPatientId"]
    assert data["user"]["email"] == "arijit@example.com" and data["user"]["language"] == "bn"
    assert pid.startswith("pat-")

    # 2. Duplicate email is rejected
    dup = client.post("/auth/signup", json={
        "name": "Dup",
        "email": "arijit@example.com",
        "password": "password123",
    })
    assert dup.status_code == 409

    # 3. Wrong password returns 401
    bad = client.post("/auth/login", json={"email": "arijit@example.com", "password": "wrong"})
    assert bad.status_code == 401

    # 4. /auth/me and isolation: cannot access seeded Papa
    h1 = {"Authorization": f"Bearer {tok1}"}
    assert client.get("/auth/me", headers=h1).json()["name"] == "Arijit Sen"
    assert client.get("/patients/pat-papa/home", headers=h1).status_code == 403
    assert [p["id"] for p in client.get("/family/profiles", headers=h1).json()] == [pid]

    # 5. Re-login issues a fresh token; old token is revoked
    r2 = client.post("/auth/login", json={"email": "ARIJIT@EXAMPLE.COM", "password": "password123"})
    assert r2.status_code == 200
    tok2 = r2.json()["token"]
    assert tok2 != tok1
    assert client.get("/auth/me", headers=h1).status_code == 401
    h2 = {"Authorization": f"Bearer {tok2}"}
    assert client.get("/auth/me", headers=h2).status_code == 200

    # 6. Logout invalidates the user's token
    assert client.post("/auth/logout", headers=h2).json()["loggedOut"] is True
    assert client.get("/auth/me", headers=h2).status_code == 401

    # 7. Demo token stays usable even after /auth/logout
    assert client.post("/auth/logout", headers=DEMO_H).json()["loggedOut"] is True
    assert client.get("/auth/me", headers=DEMO_H).status_code == 200
    assert len(client.get("/family/profiles", headers=DEMO_H).json()) == 3
