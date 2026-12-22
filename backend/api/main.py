"""FastAPI application factory — the one and only backend."""

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from api.auth import Viewer
from api.repositories.land_records import PersistenceError
from api.routes.health import router as health_router
from api.security import RateLimitMiddleware, SecurityHeadersMiddleware
from api.routes.records import router as records_router
from api.services.land_record_service import LandRecordService
from api.services.record_processing_service import RecordProcessingService


def _cors_origins() -> list[str]:
    # Keep cross-origin access closed unless a deployment explicitly opts in.
    configured = os.getenv("LAND_RECORD_API_CORS_ORIGINS", "")
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


def create_app(*, land_record_service: LandRecordService | None = None) -> FastAPI:
    # Hide the interactive API docs in production deployments.
    docs_disabled = os.getenv("LAND_RECORD_DISABLE_DOCS", "").strip() in {"1", "true", "yes"}
    app = FastAPI(
        title="Land Record API",
        version="1.0.0",
        description="Upload land-record documents for OCR digitization, validation, and persistence.",
        docs_url=None if docs_disabled else "/docs",
        redoc_url=None if docs_disabled else "/redoc",
        openapi_url=None if docs_disabled else "/openapi.json",
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimitMiddleware)
    origins = _cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=origins != ["*"],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
    @app.exception_handler(PersistenceError)
    async def persistence_error_handler(request: Request, exc: PersistenceError):
        return JSONResponse(status_code=502, content={"detail": "Database request failed"})

    app.state.land_record_service = land_record_service or LandRecordService()
    app.state.record_processing_service = RecordProcessingService(app.state.land_record_service)
    app.include_router(health_router)
    app.include_router(records_router, prefix="/api/v1")

    @app.get("/api/v1/stats", summary="Real dashboard statistics")
    async def record_stats(actor: Viewer):
        return await app.state.land_record_service.stats()

    @app.get("/api/v1/export", summary="Export all records as CSV or JSON")
    async def export_records(actor: Viewer, format: str = "json"):
        """Server-side export for LRMS/DILRMP-style downstream integration."""
        records = await app.state.land_record_service.list(limit=100, offset=0)
        rows = [record.model_dump(mode="json") for record in records]
        if format == "csv":
            import csv
            import io

            columns = [
                "id", "owner_name", "father_name", "district", "tehsil", "village",
                "khata_number", "khasra_number", "area", "area_unit", "land_type",
                "latitude", "longitude", "status", "overall_confidence",
                "language", "duplicate_of", "reviewed_by", "created_at",
            ]
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            return PlainTextResponse(
                buffer.getvalue(), media_type="text/csv",
                headers={"Content-Disposition": "attachment; filename=land-records.csv"},
            )
        return JSONResponse(
            {"records": rows},
            headers={"Content-Disposition": "attachment; filename=land-records.json"},
        )

    @app.get("/api/v1/documents/{filename}", include_in_schema=False)
    async def serve_document(filename: str, actor: Viewer) -> FileResponse:
        """Serve a retained original document for officer review."""
        from api.services.record_processing_service import document_storage_dir

        # Only our generated names (<uuid>.<ext>) are servable; no traversal.
        if Path(filename).name != filename or Path(filename).suffix.casefold() not in {".png", ".jpg", ".jpeg", ".pdf"}:
            raise HTTPException(status_code=404, detail="Document not found")
        path = document_storage_dir() / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Document not found")
        return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})

    return app


app = create_app()
