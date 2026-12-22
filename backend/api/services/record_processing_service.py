"""Bridge the OCR pipeline to persisted FastAPI records.

This is the single document-processing path for the whole system. It owns
upload validation, temporary-file lifecycle, language selection, and the
hand-off to persistence. If persistence is unavailable the pipeline result is
still returned so OCR work is never silently lost.
"""

import asyncio
import copy
import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile, status

from api.repositories.land_records import PersistenceConfigurationError, PersistenceError
from api.schemas.records import LandRecordCreate
from api.services.land_record_service import LandRecordService
from app.services.document_ingestion_service import MAX_DOCUMENT_SIZE_BYTES, SUPPORTED_FORMATS
from app.services.ocr_pipeline_service import process_land_record_document
from app.services.ocr_service import SUPPORTED_OCR_LANGUAGES


class RecordProcessingService:
    """Run the document pipeline, then persist its structured result."""

    def __init__(self, record_service: LandRecordService) -> None:
        self._record_service = record_service

    async def process(self, document: UploadFile, language: str = "eng") -> dict[str, Any]:
        if not document.filename:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A document filename is required")

        language = language.casefold()
        if language not in SUPPORTED_OCR_LANGUAGES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported OCR language. Supported languages: {', '.join(sorted(SUPPORTED_OCR_LANGUAGES))}",
            )

        suffix = Path(document.filename).suffix.casefold()
        if suffix not in SUPPORTED_FORMATS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported document format. Supported formats: JPG, JPEG, PNG",
            )

        temp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix="land-record-api-", suffix=suffix, delete=False) as temporary:
                temp_path = temporary.name
                total = 0
                while chunk := await document.read(64 * 1024):
                    total += len(chunk)
                    if total > MAX_DOCUMENT_SIZE_BYTES:
                        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Document exceeds 20 MiB")
                    temporary.write(chunk)

            # OCR is CPU-bound and synchronous; keep it off the event loop so
            # one upload cannot block every other request.
            result = await asyncio.to_thread(process_land_record_document, temp_path, language=language)
        finally:
            if temp_path:
                try:
                    os.unlink(temp_path)
                except FileNotFoundError:
                    pass

        public_result = copy.deepcopy(result)
        if isinstance(public_result.get("document"), dict):
            public_result["document"].pop("source_path", None)
            public_result["document"]["filename"] = document.filename

        if result.get("status") == "failed":
            return {"pipeline": public_result, "record": None, "persistence_error": None}

        try:
            record = await self._record_service.create(self._to_land_record(result))
        except PersistenceConfigurationError:
            return {
                "pipeline": public_result,
                "record": None,
                "persistence_error": "Database persistence is not configured; the OCR result was not saved.",
            }
        except PersistenceError:
            return {
                "pipeline": public_result,
                "record": None,
                "persistence_error": "Database request failed; the OCR result was not saved.",
            }
        return {"pipeline": public_result, "record": record, "persistence_error": None}

    @staticmethod
    def _to_land_record(result: dict[str, Any]) -> LandRecordCreate:
        normalized = result.get("normalized_data") if isinstance(result.get("normalized_data"), dict) else {}
        validation = result.get("validation") if isinstance(result.get("validation"), dict) else None
        area = normalized.get("area") if isinstance(normalized.get("area"), dict) else {}
        return LandRecordCreate(
            owner_name=normalized.get("owner_name"),
            father_name=normalized.get("father_name"),
            district=normalized.get("district"),
            tehsil=normalized.get("tehsil"),
            village=normalized.get("village"),
            khata_number=normalized.get("khata_number"),
            khasra_number=normalized.get("khasra_number"),
            area=area.get("value"),
            area_unit=area.get("unit"),
            land_type=normalized.get("land_type"),
            validation_status="valid" if validation and validation.get("is_valid") else "needs_review",
            validation_result=validation,
            confidence=result.get("confidence") if isinstance(result.get("confidence"), dict) else None,
            processing_status=str(result.get("status", "unknown")),
        )
