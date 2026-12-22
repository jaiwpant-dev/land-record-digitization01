"""Application service for database-backed land records."""

from __future__ import annotations

from uuid import UUID

from collections import Counter
from datetime import datetime, timezone

from api.repositories.land_records import default_repository
from api.schemas.records import AuditEntry, LandRecordCreate, LandRecordRead, LandRecordUpdate, ReviewRequest, StatsResponse


class LandRecordService:
    def __init__(self, repository=None) -> None:
        self._repository = repository or default_repository()

    async def create_document(self, document: dict) -> None:
        create = getattr(self._repository, "create_document", None)
        if create is not None:
            await create(document)

    async def create(self, record: LandRecordCreate) -> LandRecordRead:
        row = await self._repository.create(record.model_dump(mode="json", exclude_none=True))
        return LandRecordRead.model_validate(row)

    async def get(self, record_id: str | int | UUID) -> LandRecordRead:
        return LandRecordRead.model_validate(await self._repository.get(str(record_id)))

    async def list(self, *, limit: int, offset: int) -> list[LandRecordRead]:
        rows = await self._repository.list(limit=limit, offset=offset)
        return [LandRecordRead.model_validate(row) for row in rows]

    async def update(self, record_id: str | int | UUID, record: LandRecordUpdate) -> LandRecordRead:
        values = record.model_dump(mode="json", exclude_unset=True)
        return LandRecordRead.model_validate(await self._repository.update(str(record_id), values))

    async def delete(self, record_id: str | int | UUID, actor: str = "system") -> None:
        await self.audit(str(record_id), actor, "deleted")
        await self._repository.delete(str(record_id))

    async def find_duplicates(self, identity: dict) -> list[dict]:
        if not identity.get("khata_number") or not identity.get("khasra_number"):
            return []
        return await self._repository.find_duplicates(identity)

    async def audit(self, record_id: str, actor: str, action: str,
                    old_value: dict | None = None, new_value: dict | None = None) -> None:
        try:
            await self._repository.audit_insert({
                "record_id": record_id, "actor": actor, "action": action,
                "old_value": old_value, "new_value": new_value,
            })
        except Exception:
            pass  # audit must never break the primary operation

    async def audit_trail(self, record_id: str) -> list[AuditEntry]:
        rows = await self._repository.audit_list(str(record_id))
        return [AuditEntry.model_validate(row) for row in rows]

    # Fields an officer may correct during review.
    REVIEWABLE_FIELDS = {
        "owner_name", "father_name", "district", "tehsil", "village",
        "khata_number", "khasra_number", "area", "area_unit", "land_type",
        "latitude", "longitude",
    }

    async def review(self, record_id: str, review: ReviewRequest, actor: str) -> LandRecordRead:
        current = await self.get(record_id)
        corrections = {
            field: value for field, value in review.corrections.items()
            if field in self.REVIEWABLE_FIELDS and str(getattr(current, field, None)) != str(value)
        }
        old_values = {field: getattr(current, field, None) for field in corrections}
        # Decimal etc. must be JSON-safe for storage/audit.
        old_values = {k: (str(v) if v is not None and not isinstance(v, (str, int, float)) else v)
                      for k, v in old_values.items()}

        updates: dict = dict(corrections)
        updates["reviewed_by"] = actor
        updates["reviewed_at"] = datetime.now(timezone.utc).isoformat()
        if corrections:
            updates["corrections"] = {
                field: {"old": old_values[field], "new": corrections[field]}
                for field in corrections
            }
        if review.action == "approve":
            updates["status"] = "complete"
            updates["validation_status"] = "valid"
        else:
            updates["status"] = "rejected"
            updates["validation_status"] = "rejected"

        row = await self._repository.update(str(record_id), updates)
        await self.audit(
            str(record_id), actor,
            "approved" if review.action == "approve" else "rejected",
            old_value=old_values or None,
            new_value={**corrections, **({"note": review.note} if review.note else {})} or None,
        )
        return LandRecordRead.model_validate(row)


    async def stats(self) -> StatsResponse:
        rows = await self._repository.stats_rows()
        confidences = [
            float(row["overall_confidence"]) for row in rows
            if row.get("overall_confidence") is not None
        ]
        def bucket(value: float) -> str:
            return "90-100" if value >= 90 else "60-89" if value >= 60 else "below-60"

        return StatsResponse(
            total_records=len(rows),
            by_status=dict(Counter(row.get("status") or "unknown" for row in rows)),
            by_language=dict(Counter(row.get("language") or "unknown" for row in rows)),
            by_district=dict(Counter(row.get("district") or "unknown" for row in rows)),
            confidence_buckets=dict(Counter(bucket(c) for c in confidences)),
            duplicates_flagged=sum(1 for row in rows if row.get("duplicate_of")),
            reviewed_records=sum(1 for row in rows if row.get("reviewed_by")),
            average_confidence=round(sum(confidences) / len(confidences), 2) if confidences else None,
        )
