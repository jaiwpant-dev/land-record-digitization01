"""Land-record persistence: Supabase/PostgREST in production, SQLite locally.

There is exactly one column list (RECORD_COLUMNS). Payloads are sent as-is —
no silent filtering or renaming. A contract test keeps this list in sync
with the SQL migrations, so schema drift fails loudly in tests instead of
dropping fields in production.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)


# Every column the application writes to land_records (schema v2).
# id/created_at/updated_at are database-generated and read back.
RECORD_COLUMNS = (
    "document_id", "document_url", "language",
    "owner_name", "father_name", "district", "tehsil", "village",
    "khata_number", "khasra_number", "area", "area_unit", "land_type",
    "record_date", "status", "validation_status", "validation_result",
    "confidence", "overall_confidence", "processing_status",
    "raw_ocr_text", "extracted_data", "normalized_data",
    "duplicate_of", "reviewed_by", "reviewed_at", "corrections",
    "latitude", "longitude",
)

# Parcel identity used for duplicate detection.
PARCEL_IDENTITY_FIELDS = ("district", "tehsil", "village", "khata_number", "khasra_number")

JSON_COLUMNS = {"validation_result", "confidence", "extracted_data", "normalized_data", "corrections"}


class PersistenceConfigurationError(RuntimeError):
    """Raised when the API has not received usable Supabase credentials."""


class RecordNotFoundError(LookupError):
    """Raised when a requested record is absent from the database."""


class PersistenceError(RuntimeError):
    """Raised for a database failure that is safe to expose as a generic API error."""


def _clean_payload(values: dict[str, Any]) -> dict[str, Any]:
    """Keep only known columns; unknown keys are a bug, not data to drop quietly."""
    unknown = set(values) - set(RECORD_COLUMNS)
    if unknown:
        raise PersistenceError(f"Unknown land_records columns: {sorted(unknown)}")
    return {key: value for key, value in values.items() if value is not None}


class SupabaseLandRecordRepository:
    """Keep all PostgREST details outside routes and application services."""

    table_name = "land_records"

    def __init__(
        self, *, url: str | None = None, key: str | None = None, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._url = (url or os.getenv("SUPABASE_URL", "")).rstrip("/")
        self._key = key or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_ANON_KEY", "")
        self._transport = transport

    def _headers(self, *, return_representation: bool = False) -> dict[str, str]:
        if not self._url or not self._key:
            raise PersistenceConfigurationError(
                "Database persistence is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
            )
        headers = {"apikey": self._key}
        # Legacy service_role keys are JWTs and also go in Authorization.
        # New sb_secret_/sb_publishable_ keys are not JWTs: sending them as
        # a Bearer token makes PostgREST reject the request, so they are
        # sent only as the apikey header.
        if not self._key.startswith("sb_"):
            headers["Authorization"] = f"Bearer {self._key}"
        if return_representation:
            headers["Prefer"] = "return=representation"
        return headers

    @property
    def _endpoint(self) -> str:
        return f"{self._url}/rest/v1/{self.table_name}"

    async def _request(
        self, method: str, *, params: Mapping[str, str] | None = None, json: dict[str, Any] | None = None,
        return_representation: bool = False, table: str | None = None,
    ) -> list[dict[str, Any]]:
        headers = self._headers(return_representation=return_representation)
        endpoint = f"{self._url}/rest/v1/{table}" if table else self._endpoint
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
                response = await client.request(method, endpoint, headers=headers, params=params, json=json)
        except httpx.HTTPError as exc:
            logger.error("Supabase request error: %s", exc)
            raise PersistenceError("Database request failed") from exc

        if response.status_code >= 400:
            # Log status + PostgREST error body for operators; the API
            # response to clients stays generic.
            logger.error(
                "Supabase %s %s failed: %s %s",
                method, endpoint, response.status_code, response.text[:500],
            )
            raise PersistenceError("Database request failed")
        if not response.content:
            return []
        payload = response.json()
        if not isinstance(payload, list):
            raise PersistenceError("Database returned an unexpected response")
        return payload

    async def create(self, values: dict[str, Any]) -> dict[str, Any]:
        rows = await self._request("POST", json=_clean_payload(values), return_representation=True)
        if not rows:
            raise PersistenceError("Database did not return the created record")
        return rows[0]

    async def get(self, record_id: str) -> dict[str, Any]:
        rows = await self._request("GET", params={"id": f"eq.{record_id}", "select": "*"})
        if not rows:
            raise RecordNotFoundError(record_id)
        return rows[0]

    async def list(self, *, limit: int, offset: int) -> list[dict[str, Any]]:
        return await self._request(
            "GET", params={"select": "*", "order": "created_at.desc", "limit": str(limit), "offset": str(offset)}
        )

    async def update(self, record_id: str, values: dict[str, Any]) -> dict[str, Any]:
        payload = _clean_payload(values)
        if not payload:
            return await self.get(record_id)
        rows = await self._request(
            "PATCH", params={"id": f"eq.{record_id}"}, json=payload, return_representation=True
        )
        if not rows:
            raise RecordNotFoundError(record_id)
        return rows[0]

    async def delete(self, record_id: str) -> None:
        await self.get(record_id)
        await self._request("DELETE", params={"id": f"eq.{record_id}"})

    async def stats_rows(self) -> list[dict[str, Any]]:
        return await self._request(
            "GET", params={"select": "status,language,overall_confidence,district,duplicate_of,reviewed_by", "limit": "10000"}
        )

    async def find_duplicates(self, identity: dict[str, Any]) -> list[dict[str, Any]]:
        params = {"select": "id,owner_name,status,created_at", "limit": "10"}
        for field in PARCEL_IDENTITY_FIELDS:
            if identity.get(field):
                params[field] = f"ilike.{identity[field]}"
        if len(params) <= 2:
            return []
        return await self._request("GET", params=params)

    async def create_document(self, document: dict[str, Any]) -> None:
        # land_records.document_id is a foreign key to documents(id), so the
        # document row must exist before the record is inserted.
        await self._request("POST", json=document, table="documents")

    async def audit_insert(self, entry: dict[str, Any]) -> None:
        await self._request("POST", json=entry, table="audit_log")

    async def audit_list(self, record_id: str) -> list[dict[str, Any]]:
        return await self._request(
            "GET", table="audit_log",
            params={"record_id": f"eq.{record_id}", "order": "created_at.asc", "select": "*"},
        )


class SqliteLandRecordRepository:
    """Local-first persistence so the system works end-to-end without Supabase.

    Used automatically when SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY are not
    set. The table mirrors RECORD_COLUMNS exactly.
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        configured = db_path or os.getenv("LAND_RECORD_DB_PATH")
        self._path = Path(configured) if configured else (
            Path(__file__).resolve().parents[2] / "data" / "land_records.db"
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        columns = ", ".join(f"{name} TEXT" for name in RECORD_COLUMNS)
        with self._connect() as conn:
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS land_records ("
                f"id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, {columns})"
            )
            # Local migration: add columns introduced after first creation.
            existing = {row[1] for row in conn.execute("PRAGMA table_info(land_records)")}
            for name in RECORD_COLUMNS:
                if name not in existing:
                    conn.execute(f"ALTER TABLE land_records ADD COLUMN {name} TEXT")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS documents ("
                "id TEXT PRIMARY KEY, filename TEXT NOT NULL, storage_path TEXT, "
                "media_type TEXT, size_bytes INTEGER, page_count INTEGER, "
                "language TEXT, uploaded_by TEXT, created_at TEXT NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS audit_log ("
                "id TEXT PRIMARY KEY, record_id TEXT, actor TEXT, action TEXT NOT NULL, "
                "old_value TEXT, new_value TEXT, created_at TEXT NOT NULL)"
            )

    @staticmethod
    def _encode(values: dict[str, Any]) -> dict[str, Any]:
        return {
            key: (json.dumps(value, ensure_ascii=False) if key in JSON_COLUMNS and value is not None else value)
            for key, value in values.items()
        }

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        for key in JSON_COLUMNS:
            if isinstance(data.get(key), str):
                try:
                    data[key] = json.loads(data[key])
                except json.JSONDecodeError:
                    pass
        for key in ("area", "overall_confidence", "latitude", "longitude"):
            if data.get(key) is not None:
                try:
                    data[key] = float(data[key])
                except (TypeError, ValueError):
                    pass
        return data

    async def create(self, values: dict[str, Any]) -> dict[str, Any]:
        payload = self._encode(_clean_payload(values))
        now = datetime.now(timezone.utc).isoformat()
        row = {"id": str(uuid.uuid4()), "created_at": now, "updated_at": now, **payload}
        columns = ", ".join(row)
        placeholders = ", ".join("?" for _ in row)
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO land_records ({columns}) VALUES ({placeholders})",
                list(row.values()),
            )
        return await self.get(row["id"])

    async def get(self, record_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM land_records WHERE id = ?", (record_id,)).fetchone()
        if row is None:
            raise RecordNotFoundError(record_id)
        return self._decode(row)

    async def list(self, *, limit: int, offset: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM land_records ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [self._decode(row) for row in rows]

    async def update(self, record_id: str, values: dict[str, Any]) -> dict[str, Any]:
        await self.get(record_id)
        payload = self._encode(_clean_payload(values))
        if payload:
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            assignments = ", ".join(f"{key} = ?" for key in payload)
            with self._connect() as conn:
                conn.execute(
                    f"UPDATE land_records SET {assignments} WHERE id = ?",
                    [*payload.values(), record_id],
                )
        return await self.get(record_id)

    async def delete(self, record_id: str) -> None:
        await self.get(record_id)
        with self._connect() as conn:
            conn.execute("DELETE FROM land_records WHERE id = ?", (record_id,))

    async def stats_rows(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, language, overall_confidence, district, duplicate_of, reviewed_by FROM land_records"
            ).fetchall()
        return [self._decode(row) for row in rows]

    async def find_duplicates(self, identity: dict[str, Any]) -> list[dict[str, Any]]:
        clauses, values = [], []
        for field in PARCEL_IDENTITY_FIELDS:
            if identity.get(field):
                clauses.append(f"LOWER({field}) = LOWER(?)")
                values.append(str(identity[field]))
        if not clauses:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, owner_name, status, created_at FROM land_records WHERE "
                + " AND ".join(clauses) + " ORDER BY created_at ASC LIMIT 10",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    async def create_document(self, document: dict[str, Any]) -> None:
        row = {
            "id": document["id"],
            "filename": document.get("filename") or "document",
            "storage_path": document.get("storage_path"),
            "media_type": document.get("media_type"),
            "size_bytes": document.get("size_bytes"),
            "page_count": document.get("page_count"),
            "language": document.get("language"),
            "uploaded_by": document.get("uploaded_by"),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._connect() as conn:
            conn.execute(
                f"INSERT OR IGNORE INTO documents ({', '.join(row)}) "
                f"VALUES ({', '.join('?' for _ in row)})",
                tuple(row.values()),
            )

    async def audit_insert(self, entry: dict[str, Any]) -> None:
        row = {
            "id": str(uuid.uuid4()),
            "record_id": entry.get("record_id"),
            "actor": entry.get("actor"),
            "action": entry["action"],
            "old_value": json.dumps(entry["old_value"], ensure_ascii=False) if entry.get("old_value") else None,
            "new_value": json.dumps(entry["new_value"], ensure_ascii=False) if entry.get("new_value") else None,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO audit_log ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                list(row.values()),
            )

    async def audit_list(self, record_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE record_id = ? ORDER BY created_at ASC",
                (record_id,),
            ).fetchall()
        entries = []
        for row in rows:
            entry = dict(row)
            for key in ("old_value", "new_value"):
                if isinstance(entry.get(key), str):
                    try:
                        entry[key] = json.loads(entry[key])
                    except json.JSONDecodeError:
                        pass
            entries.append(entry)
        return entries


def default_repository():
    """Supabase when configured, otherwise local SQLite (demo/dev)."""
    if os.getenv("SUPABASE_URL") and (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_ANON_KEY")):
        return SupabaseLandRecordRepository()
    return SqliteLandRecordRepository()
