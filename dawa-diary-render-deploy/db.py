"""db.py - opens the database connection. Nothing medical lives here.

SQLite is used for the demo. To use Postgres/Supabase later, only change
DATABASE_URL in .env (for example postgresql+psycopg://user:pass@host/db).
"""
import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./dawa.db")

# SQLite needs this flag because FastAPI uses several threads.
_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=_connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
Base = declarative_base()


def get_db():
    """FastAPI dependency: gives each request its own session, then closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Create all tables that do not exist yet (called once at startup)."""
    import models  # noqa: F401  (importing registers the tables)
    Base.metadata.create_all(bind=engine)
