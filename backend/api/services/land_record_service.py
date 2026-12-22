"""Application service for database-backed land records."""

from uuid import UUID

from collections import Counter

from api.repositories.land_records import default_repository
from api.schemas.records import LandRecordCreate, LandRecordRead, LandRecordUpdate, StatsResponse


class LandRecordService:
    def __init__(self, repository=None) -> None:
        self._repository = repository or default_repository()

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

    async def delete(self, record_id: str | int | UUID) -> None:
        await self._repository.delete(str(record_id))


    async def stats(self) -> StatsResponse:
        rows = await self._repository.stats_rows()
        confidences = [
            float(row["overall_confidence"]) for row in rows
            if row.get("overall_confidence") is not None
        ]
        return StatsResponse(
            total_records=len(rows),
            by_status=dict(Counter(row.get("status") or "unknown" for row in rows)),
            by_language=dict(Counter(row.get("language") or "unknown" for row in rows)),
            average_confidence=round(sum(confidences) / len(confidences), 2) if confidences else None,
        )
