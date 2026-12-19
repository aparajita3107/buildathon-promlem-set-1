"""main.py - starts the API. Run:  uvicorn main:app --reload --port 8000

Importing `memory` runs its startup check: the server REFUSES TO START if GENIFFY_API_KEY is missing.
"""
import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()
import memory  # noqa: E402,F401  (startup check for the Geniffy key)
from pathlib import Path

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402

from auth import demo_mode  # noqa: E402
from db import SessionLocal, init_db  # noqa: E402
from routers import (access, ai, allergies, appointments, auth_api, doctor, emergency, family, med_photo, medicines,  # noqa: E402
                     memory_api, patients, pharmacy, prescriptions, reports, visits)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("dawa")


@asynccontextmanager
async def lifespan(app):
    if not demo_mode() and not os.getenv("APP_SECRET"):
        raise RuntimeError("APP_SECRET must be set when DEMO_MODE=false (it salts the OTP/link hashes).")
    init_db()
    if demo_mode():
        import seed
        with SessionLocal() as db:
            if seed.seed(db):
                log.info("Seeded TEST data (Papa, Mummy, Dadi).")
    yield


app = FastAPI(title="Dawa Diary API (test data only)", lifespan=lifespan)

# CORS: only your frontend's origin(s). The extra headers are the ones api.ts sends.
_origins = [o.strip() for o in os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
                   allow_headers=["Authorization", "X-Patient-Id", "Content-Type"])


@app.middleware("http")
async def mark_real_backend(request, call_next):
    """Lets you tell a REAL backend response from the frontend's silent demo fallback (see Network tab)."""
    response = await call_next(request)
    response.headers["X-Dawa-Backend"] = "real"
    response.headers["Cache-Control"] = "no-store"
    return response


_DEMO_HTML = Path(__file__).parent / "static" / "index.html"


@app.get("/", include_in_schema=False)
def demo_ui():
    return FileResponse(_DEMO_HTML)


@app.get("/health")
def health():
    return {"status": "ok", "backend": "real", "demo_mode": demo_mode(), "memory_configured": True}


for r in (auth_api, family, patients, allergies, visits, medicines, med_photo, prescriptions, reports, ai, doctor, access, appointments,
          memory_api, emergency, pharmacy):
    app.include_router(r.router)
