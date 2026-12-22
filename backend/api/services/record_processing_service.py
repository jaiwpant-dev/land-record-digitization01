"""Bridge the OCR pipeline to persisted FastAPI records.

This is the single document-processing path for the whole system. It owns
upload validation, document storage, language selection, and the hand-off to
persistence. The original document is always retained so an officer can
review it later, and every processing attempt is persisted — including
failures. If persistence is unavailable the pipeline result is still
returned so OCR work is never silently lost.
"""

import asyncio
import copy
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile, status

from api.repositories.land_records import PersistenceConfigurationError, PersistenceError
from api.schemas.records import LandRecordCreate
from api.services.land_record_service import LandRecordService
from app.services.document_ingestion_service import MAX_DOCUMENT_SIZE_BYTES, SUPPORTED_FORMATS
from app.services.ocr_pipeline_service import process_land_record_document
from app.services.ocr_service import AUTO_LANGUAGE, SUPPORTED_OCR_LANGUAGES


def document_storage_dir() -> Path:
    configured = os.getenv("LAND_RECORD_DOCUMENT_DIR")
    path = Path(configured) if configured else (
        Path(__file__).resolve().parents[2] / "data" / "documents"
    )
    path.mkdir(parents=True, exist_ok=True)
    return path


class RecordProcessingService:
    """Store the document, run the pipeline, persist the structured result."""

    def __init__(self, record_service: LandRecordService) -> None:
        self._record_service = record_service

    async def process(self, document: UploadFile, language: str = "eng", actor: str = "system") -> dict[str, Any]:
        if not document.filename:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A document filename is required")

        language = language.casefold()
        if language != AUTO_LANGUAGE and language not in SUPPORTED_OCR_LANGUAGES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported OCR language. Supported languages: {', '.join(sorted(SUPPORTED_OCR_LANGUAGES))}, auto",
            )

        suffix = Path(document.filename).suffix.casefold()
        if suffix not in SUPPORTED_FORMATS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported document format. Supported formats: JPG, JPEG, PNG, PDF",
            )

        content = bytearray()
        while chunk := await document.read(64 * 1024):
            content.extend(chunk)
            if len(content) > MAX_DOCUMENT_SIZE_BYTES:
                raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Document exceeds 20 MiB")

        # Retain the original document permanently for officer review.
        document_id = str(uuid.uuid4())
        stored_name = f"{document_id}{suffix}"
        stored_path = document_storage_dir() / stored_name
        stored_path.write_bytes(bytes(content))
        document_url = f"/api/v1/documents/{stored_name}"

        # OCR is CPU-bound and synchronous; keep it off the event loop so one
        # upload cannot block every other request.
        result = await asyncio.to_thread(
            process_land_record_document, str(stored_path), language=language
        )

        public_result = copy.deepcopy(result)
        if isinstance(public_result.get("document"), dict):
            public_result["document"].pop("source_path", None)
            public_result["document"]["filename"] = document.filename
        public_result["document_url"] = document_url
        public_result["document_id"] = document_id

        effective_language = result.get("detected_language") or language
        record_data = self._to_land_record(
            result, document_id=document_id, document_url=document_url,
            language=effective_language,
        )

        # Duplicate detection: same parcel identity as an existing record
        # routes this upload to review instead of silently double-counting.
        duplicates = await self._record_service.find_duplicates({
            "district": record_data.district, "tehsil": record_data.tehsil,
            "village": record_data.village, "khata_number": record_data.khata_number,
            "khasra_number": record_data.khasra_number,
        })
        if duplicates and record_data.status != "failed":
            record_data.duplicate_of = str(duplicates[0]["id"])
            if record_data.status == "complete":
                record_data.status = "needs_review"
                record_data.validation_status = "needs_review"
                public_result["status"] = "needs_review"
            public_result.setdefault("review_reasons", []).append("duplicate_suspected")
            public_result["duplicate_of"] = record_data.duplicate_of
        try:
            await self._record_service.create_document({
                "id": document_id,
                "filename": document.filename or stored_name,
                "storage_path": stored_name,
                "media_type": document.content_type,
                "size_bytes": len(content),
                "language": effective_language,
                "uploaded_by": actor,
            })
            record = await self._record_service.create(record_data)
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
        await self._record_service.audit(
            str(record.id), actor, "processed",
            new_value={"status": record.status, "language": effective_language,
                       "duplicate_of": record_data.duplicate_of},
        )
        return {"pipeline": public_result, "record": record, "persistence_error": None}

    @staticmethod
    def _to_land_record(
        result: dict[str, Any], *, document_id: str, document_url: str, language: str
    ) -> LandRecordCreate:
        normalized = result.get("normalized_data") if isinstance(result.get("normalized_data"), dict) else {}
        validation = result.get("validation") if isinstance(result.get("validation"), dict) else None
        confidence = result.get("confidence") if isinstance(result.get("confidence"), dict) else None
        area = normalized.get("area") if isinstance(normalized.get("area"), dict) else {}
        pipeline_status = str(result.get("status", "unknown"))
        return LandRecordCreate(
            document_id=document_id,
            document_url=document_url,
            language=language,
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
            status=pipeline_status,
            validation_status=(
                "valid" if pipeline_status == "complete"
                else "failed" if pipeline_status == "failed"
                else "needs_review"
            ),
            validation_result=validation,
            confidence=confidence,
            overall_confidence=(confidence or {}).get("overall_confidence"),
            processing_status=pipeline_status,
            raw_ocr_text=result.get("raw_ocr_text") or None,
            extracted_data=result.get("extracted_data") if isinstance(result.get("extracted_data"), dict) else None,
            normalized_data=normalized or None,
        )
