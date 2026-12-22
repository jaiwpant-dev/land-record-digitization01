"""Public schemas for persisted land records (schema v2)."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _LandRecordFields(BaseModel):
    model_config = ConfigDict(extra="ignore")

    document_id: str | None = Field(default=None, max_length=100)
    document_url: str | None = Field(default=None, max_length=2048)
    language: str | None = Field(default=None, max_length=10)
    owner_name: str | None = Field(default=None, max_length=500)
    father_name: str | None = Field(default=None, max_length=500)
    district: str | None = Field(default=None, max_length=255)
    tehsil: str | None = Field(default=None, max_length=255)
    village: str | None = Field(default=None, max_length=255)
    khata_number: str | None = Field(default=None, max_length=100)
    khasra_number: str | None = Field(default=None, max_length=100)
    area: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    area_unit: str | None = Field(default=None, max_length=50)
    land_type: str | None = Field(default=None, max_length=100)
    record_date: str | None = Field(default=None, max_length=50)
    status: str | None = Field(default=None, max_length=50)
    validation_status: str | None = Field(default=None, max_length=50)
    validation_result: dict[str, Any] | None = None
    confidence: dict[str, Any] | None = None
    overall_confidence: float | None = Field(default=None, ge=0, le=100)
    processing_status: str | None = Field(default=None, max_length=50)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    duplicate_of: str | None = Field(default=None, max_length=100)
    reviewed_by: str | None = Field(default=None, max_length=255)
    reviewed_at: str | None = Field(default=None, max_length=50)
    corrections: dict[str, Any] | None = None
    raw_ocr_text: str | None = None
    extracted_data: dict[str, Any] | None = None
    normalized_data: dict[str, Any] | None = None


class LandRecordCreate(_LandRecordFields):
    """Data accepted when a land record is first persisted."""


class LandRecordUpdate(_LandRecordFields):
    """Partial update for a persisted land record."""


class LandRecordRead(_LandRecordFields):
    """Database-backed land record returned by the API."""

    id: UUID | int | str
    created_at: datetime | str
    updated_at: datetime | str


class RecordListResponse(BaseModel):
    records: list[LandRecordRead]


class StatsResponse(BaseModel):
    total_records: int
    by_status: dict[str, int]
    by_language: dict[str, int]
    by_district: dict[str, int] = {}
    confidence_buckets: dict[str, int] = {}
    duplicates_flagged: int = 0
    reviewed_records: int = 0
    average_confidence: float | None


class ReviewRequest(BaseModel):
    """Officer review: optional field corrections plus a decision."""

    action: str = Field(pattern="^(approve|reject)$")
    corrections: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=1000)


class AuditEntry(BaseModel):
    id: str
    record_id: str | None = None
    actor: str | None = None
    action: str
    old_value: dict[str, Any] | None = None
    new_value: dict[str, Any] | None = None
    created_at: str


class AuditListResponse(BaseModel):
    entries: list[AuditEntry]
