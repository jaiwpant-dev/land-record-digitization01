"""FastAPI application factory — the one and only backend."""

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from api.auth import Viewer
from api.routes.health import router as health_router
from api.routes.records import router as records_router
from api.services.land_record_service import LandRecordService
from api.services.record_processing_service import RecordProcessingService


def _cors_origins() -> list[str]:
    # Keep cross-origin access closed unless a deployment explicitly opts in.
    configured = os.getenv("LAND_RECORD_API_CORS_ORIGINS", "")
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


def create_app(*, land_record_service: LandRecordService | None = None) -> FastAPI:
    app = FastAPI(
        title="Land Record API",
        version="1.0.0",
        description="Upload land-record documents for OCR digitization, validation, and persistence.",
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    origins = _cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=origins != ["*"],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
    app.state.land_record_service = land_record_service or LandRecordService()
    app.state.record_processing_service = RecordProcessingService(app.state.land_record_service)
    app.include_router(health_router)
    app.include_router(records_router, prefix="/api/v1")

    @app.get("/api/v1/stats", summary="Real dashboard statistics")
    async def record_stats(actor: Viewer):
        return await app.state.land_record_service.stats()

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
