"""models.py - ALL database tables (works on SQLite and Postgres/Supabase).

Ids that the frontend sees are strings with a prefix (pat-..., med-..., vis-...), exactly like
your frontend's demo data. Times are stored as naive UTC; "today" logic uses India time (IST).
MemoryRef and AuditLog (used by memory.py) are unchanged.
"""
import secrets
from datetime import date, datetime, timezone
from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from db import Base


def _now():
    return datetime.now(timezone.utc)


def utcnow():
    """Naive UTC now - used by every table below."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id(prefix):
    return f"{prefix}-{secrets.token_hex(4)}"


class MemoryRef(Base):
    """One row per thing we saved into Geniffy.

    Why it exists: Geniffy has no 'list everything in this space' or
    'delete whole space' call, so we keep our own index of what WE wrote.
    It lets us (1) show 'What do you remember?', (2) delete one item or
    everything, (3) keep working when Geniffy is down.
    """
    __tablename__ = "memory_refs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(String(64), index=True)
    geniffy_id: Mapped[str | None] = mapped_column(String(200), nullable=True)  # "memory:12"
    kind: Mapped[str] = mapped_column(String(20))   # visit|medicine|allergy|correction|note
    text: Mapped[str] = mapped_column(Text)         # scrubbed text (blank once forgotten-pending)
    outdated: Mapped[bool] = mapped_column(Boolean, default=False)
    pending_forget: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (Index("ix_memref_patient_state", "patient_id", "outdated", "pending_forget"),)


class AuditLog(Base):
    """Who did what to which patient, and when. NEVER any medical content."""
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(String(64), index=True)  # no FK: survives Forget Me
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# =====================================================================================
# Tables for the rest of the app
# =====================================================================================
class User(Base):
    """A login identity. Your frontend sends a bearer token; we store only its SHA-256 hash."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120))
    phone_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)   # never the raw phone
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    role: Mapped[str] = mapped_column(String(20), default="patient_manager")    # patient_manager | doctor
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    language: Mapped[str] = mapped_column(String(5), default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FamilyProfile(Base):
    """One person (Papa, Mummy, Dadi...). This id is the "patient id" used everywhere."""
    __tablename__ = "family_profiles"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    nickname: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(120))
    relation: Mapped[str] = mapped_column(String(40))
    age: Mapped[int] = mapped_column(Integer, default=0)
    dob: Mapped[date | None] = mapped_column(Date, nullable=True)
    gender: Mapped[str | None] = mapped_column(String(20), nullable=True)
    blood_group: Mapped[str] = mapped_column(String(10), default="")
    avatar_emoji: Mapped[str] = mapped_column(String(16), default="🙂")
    emergency_contact_name: Mapped[str] = mapped_column(String(120), default="")
    emergency_contact_phone: Mapped[str] = mapped_column(String(40), default="")
    primary_doctor_name: Mapped[str] = mapped_column(String(120), default="")
    primary_doctor_phone: Mapped[str] = mapped_column(String(40), default="")
    hospital_name: Mapped[str] = mapped_column(String(200), default="")
    emergency_visibility: Mapped[dict] = mapped_column(JSON)  # 7 booleans (showName, showAge, ...)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Visit(Base):
    __tablename__ = "visits"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    visit_date: Mapped[date] = mapped_column(Date)
    hospital_name: Mapped[str] = mapped_column(String(200), default="")
    doctor_name: Mapped[str] = mapped_column(String(120), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("ix_visits_patient_date", "patient_id", "visit_date"),)


class Prescription(Base):
    """status 'draft' = scanned but not confirmed. Nothing becomes a medicine until it is 'confirmed'."""
    __tablename__ = "prescriptions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    visit_id: Mapped[str | None] = mapped_column(ForeignKey("visits.id"), nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(300), nullable=True)   # private folder, never served
    raw_ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    doctor_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    doctor_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    hospital_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prescribed_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    scan_confidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="draft")   # draft | confirmed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Medicine(Base):
    __tablename__ = "medicines"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    prescription_id: Mapped[str | None] = mapped_column(ForeignKey("prescriptions.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(160))
    generic_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    dose: Mapped[str] = mapped_column(String(160), default="")
    frequency: Mapped[str] = mapped_column(String(20), default="")      # "1-0-1"
    times: Mapped[dict] = mapped_column(JSON)                           # {"morning":"08:00","night":"21:00"}
    start_date: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer, default=5)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="active")   # active | completed | stopped
    stopped_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    doctor_name: Mapped[str] = mapped_column(String(120), default="")
    hospital_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    critical: Mapped[bool] = mapped_column(Boolean, default=False)      # shown on the emergency card
    memory_ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # points at memory_refs.id (no FK: Forget Me removes those rows)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("ix_medicines_patient_status", "patient_id", "status"),)


class MedicineDose(Base):
    __tablename__ = "medicine_doses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    medicine_id: Mapped[str] = mapped_column(ForeignKey("medicines.id"), index=True)
    dose_date: Mapped[date] = mapped_column(Date)
    slot: Mapped[str] = mapped_column(String(10))                       # morning | afternoon | night
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # taken | missed | pending
    taken_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (UniqueConstraint("medicine_id", "dose_date", "slot", name="uq_dose_slot"),)


class MedicineHistory(Base):
    """The medicine timeline: started / dose_changed / stopped / completed."""
    __tablename__ = "medicine_history"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    medicine_id: Mapped[str] = mapped_column(ForeignKey("medicines.id"), index=True)
    patient_id: Mapped[str] = mapped_column(String(64), index=True)
    event: Mapped[str] = mapped_column(String(14))
    old_value: Mapped[str | None] = mapped_column(String(200), nullable=True)
    new_value: Mapped[str | None] = mapped_column(String(200), nullable=True)
    event_date: Mapped[date] = mapped_column(Date)
    by_doctor: Mapped[str] = mapped_column(String(120), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")


class Allergy(Base):
    __tablename__ = "allergies"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    category: Mapped[str] = mapped_column(String(30))     # Medicine | Food | Dust/Environment | Other
    name: Mapped[str] = mapped_column(String(120))
    severity: Mapped[str] = mapped_column(String(12))     # Mild | Moderate | Severe
    memory_ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    visit_id: Mapped[str | None] = mapped_column(ForeignKey("visits.id"), nullable=True)
    type: Mapped[str] = mapped_column(String(20))         # Blood Test | X-Ray | Scan | Other
    title: Mapped[str] = mapped_column(String(200))
    hospital_name: Mapped[str] = mapped_column(String(200), default="")
    report_date: Mapped[date] = mapped_column(Date)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_values: Mapped[list] = mapped_column(JSON)  # [{name,value,unit,normalRange,status}]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("ix_reports_patient_date", "patient_id", "report_date"),)


class PrescriptionWarning(Base):
    __tablename__ = "warnings"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    prescription_id: Mapped[str | None] = mapped_column(ForeignKey("prescriptions.id"), nullable=True)
    type: Mapped[str] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(String(10))     # high | medium | info
    medicine_a: Mapped[str] = mapped_column(String(160))
    medicine_b_or_allergy: Mapped[str | None] = mapped_column(String(160), nullable=True)
    message: Mapped[dict] = mapped_column(JSON)           # {"en","hi","bn"}
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AccessGrant(Base):
    """One 'share': an OTP and a link token created together by the patient. Only hashes are stored."""
    __tablename__ = "access_grants"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    doctor_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    doctor_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    method: Mapped[str] = mapped_column(String(10), default="otp+link")
    otp_hash: Mapped[str] = mapped_column(String(64))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    scope: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime)          # when the whole share ends
    otp_expires_at: Mapped[datetime] = mapped_column(DateTime)      # OTP is valid only 10 minutes
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AccessLog(Base):
    __tablename__ = "access_logs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey("access_grants.id"), index=True)
    patient_id: Mapped[str] = mapped_column(String(64), index=True)
    viewer: Mapped[str] = mapped_column(String(120))
    hospital: Mapped[str] = mapped_column(String(200), default="")
    method: Mapped[str] = mapped_column(String(6), default="OTP")   # OTP | Link
    action: Mapped[str] = mapped_column(String(20))                 # share_created | view
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Appointment(Base):
    __tablename__ = "appointments"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    doctor_id: Mapped[str] = mapped_column(String(40), default="")
    doctor_name: Mapped[str] = mapped_column(String(120))
    speciality: Mapped[str] = mapped_column(String(80), default="")
    hospital_name: Mapped[str] = mapped_column(String(200), default="")
    date: Mapped[date] = mapped_column(Date)
    time_slot: Mapped[str] = mapped_column(String(20), default="")
    reason: Mapped[str] = mapped_column(String(300), default="")
    reminder_day_before: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(12), default="scheduled")   # scheduled | cancelled


class SosEvent(Base):
    __tablename__ = "sos_events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    location: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    contacts_notified: Mapped[list] = mapped_column(JSON)


class PharmacyOrder(Base):
    __tablename__ = "pharmacy_orders"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("family_profiles.id"), index=True)
    pharmacy_id: Mapped[str] = mapped_column(String(40))
    pharmacy_name: Mapped[str] = mapped_column(String(160))
    medicines: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(40), default="Simulated for demo")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
