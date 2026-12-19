"""schemas.py - the shapes of data the frontend SENDS (Pydantic validates every field).

Names are camelCase on purpose: they match your frontend's api.ts exactly.
Unknown extra fields are ignored (the frontend may send more than we need).
"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class FamilyIn(_In):
    nickname: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=120)
    relation: str = Field(max_length=40)
    age: int = Field(ge=0, le=125)
    bloodGroup: str = Field(default="", max_length=10)
    avatarEmoji: str = Field(default="🙂", max_length=16)
    emergencyContactName: str = Field(default="", max_length=120)
    emergencyContactPhone: str = Field(default="", max_length=40)
    primaryDoctorName: str = Field(default="", max_length=120)
    primaryDoctorPhone: str = Field(default="", max_length=40)
    hospitalName: str = Field(default="", max_length=200)


class EmergencyVisibilityIn(_In):
    showName: bool = True
    showAge: bool = True
    showBloodGroup: bool = True
    showAllergies: bool = True
    showCriticalMedicines: bool = True
    showEmergencyContact: bool = True
    showDoctor: bool = True


class AllergyIn(_In):
    name: str = Field(min_length=1, max_length=120)
    category: Literal["Medicine", "Food", "Dust/Environment", "Other"]
    severity: Literal["Mild", "Moderate", "Severe"]


class VisitIn(_In):
    date: str = Field(max_length=10)
    hospitalName: str = Field(default="", max_length=200)
    doctorName: str = Field(default="", max_length=120)
    reason: str = Field(min_length=1, max_length=300)
    notes: str | None = Field(default=None, max_length=2000)


class DoseIn(_In):
    slot: Literal["morning", "afternoon", "night"]
    status: Literal["taken", "missed", "pending"]
    date: str | None = Field(default=None, max_length=10)


class StopIn(_In):
    reason: str = Field(default="Stopped by patient", max_length=300)


class DoseChangeIn(_In):
    newDose: str = Field(min_length=1, max_length=160)
    doctorName: str = Field(default="", max_length=120)
    reason: str = Field(default="", max_length=300)


class MedDraft(_In):
    id: str = Field(default="", max_length=80)
    name: str = Field(default="", max_length=160)
    dose: str = Field(default="", max_length=160)
    morning: bool = False
    afternoon: bool = False
    night: bool = False
    days: int = Field(default=5, ge=1, le=365)


class PrescriptionIn(_In):
    draftId: str | None = Field(default=None, max_length=80)
    doctorName: str = Field(default="", max_length=120)
    hospitalName: str = Field(default="", max_length=200)
    date: str = Field(default="", max_length=10)
    reason: str = Field(default="", max_length=300)
    doctorNotes: str = Field(default="", max_length=3000)
    medicines: list[MedDraft] = Field(default_factory=list, max_length=30)


class WarningIn(_In):
    id: str = Field(default="", max_length=80)
    acknowledged: bool = False


class CheckIn(_In):
    patient_id: str = Field(max_length=64)
    medicines: list[MedDraft] = Field(default_factory=list, max_length=30)


class SaveIn(_In):
    patient_id: str = Field(max_length=64)
    prescription: PrescriptionIn
    warnings: list[WarningIn] = Field(default_factory=list, max_length=100)


class ReportValueIn(_In):
    name: str = Field(max_length=120)
    value: str = Field(max_length=40)
    unit: str = Field(default="", max_length=30)
    normalRange: str = Field(default="", max_length=60)
    status: Literal["Normal", "High", "Low"] = "Normal"


class ReportIn(_In):
    type: Literal["Blood Test", "X-Ray", "Scan", "Other"]
    title: str = Field(min_length=1, max_length=200)
    hospital: str = Field(default="", max_length=200)
    date: str = Field(max_length=10)
    imageUrl: str | None = Field(default=None, max_length=2_000_000)
    notes: str | None = Field(default=None, max_length=2000)
    values: list[ReportValueIn] = Field(default_factory=list, max_length=60)


class ExplainIn(_In):
    type: Literal["medicine", "report_value", "general"]
    name: str = Field(min_length=1, max_length=500)
    value: str | None = Field(default=None, max_length=40)
    unit: str | None = Field(default=None, max_length=30)
    language: Literal["en", "hi", "bn"] = "en"
    patient_id: str | None = Field(default=None, max_length=64)


class SummaryIn(_In):
    patient_id: str = Field(max_length=64)
    reason: str = Field(default="", max_length=300)


class ScopeIn(_In):
    allergies: bool = True
    medicines: bool = True
    visits: bool = True
    bloodHighlights: bool = True
    reports: bool = False


class OtpRequestIn(_In):
    patient_id: str = Field(max_length=64)
    scope: ScopeIn = Field(default_factory=ScopeIn)
    expiry_minutes: Literal[30, 1440] = 30


class VerifyIn(_In):
    patient_id: str = Field(max_length=64)
    otp: str = Field(min_length=4, max_length=8)


class RevokeIn(_In):
    access_id: str = Field(max_length=64)


class AppointmentIn(_In):
    patient_id: str = Field(max_length=64)
    doctorId: str = Field(default="", max_length=40)
    doctorName: str = Field(min_length=1, max_length=120)
    speciality: str = Field(default="", max_length=80)
    hospitalName: str = Field(default="", max_length=200)
    date: str = Field(max_length=10)
    timeSlot: str = Field(default="", max_length=20)
    reason: str = Field(default="", max_length=300)
    reminderDayBefore: bool = True


class SosIn(_In):
    patient_id: str = Field(max_length=64)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class OrderIn(_In):
    patient_id: str = Field(max_length=64)
    pharmacy_id: str = Field(max_length=40)
    medicines: list[str] = Field(min_length=1, max_length=30)
