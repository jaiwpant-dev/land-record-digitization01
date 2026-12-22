"""Phase 1 integration: schema contract, SQLite persistence, confidence gate."""

import asyncio
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from api.main import create_app
from api.repositories.land_records import RECORD_COLUMNS, SqliteLandRecordRepository
from app.services.ocr_pipeline_service import process_raw_ocr_text


SAMPLE_IMAGE = PROJECT_ROOT / "sample_documents" / "sample_land_record.png"
HINDI_IMAGE = PROJECT_ROOT / "sample_documents" / "synthetic_hindi_land_record.png"


def migration_columns() -> set[str]:
    columns: set[str] = set()
    for migration in sorted((PROJECT_ROOT / "supabase" / "migrations").glob("*.sql")):
        sql = migration.read_text(encoding="utf-8")
        columns.update(re.findall(r"add column if not exists (\w+)", sql))
        create = re.search(r"create table if not exists public\.land_records \((.*?)\);", sql, re.S)
        if create:
            for line in create.group(1).splitlines():
                match = re.match(r"\s*(\w+)\s+", line)
                if match and match.group(1) not in {"primary", "check", "constraint"}:
                    columns.add(match.group(1))
    return columns


class SchemaContractTests(unittest.TestCase):
    def test_every_payload_column_exists_in_migrations(self) -> None:
        missing = set(RECORD_COLUMNS) - migration_columns()
        self.assertEqual(missing, set(), f"Columns written by code but absent from migrations: {missing}")


class SqliteRepositoryTests(unittest.TestCase):
    def test_crud_and_stats_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = SqliteLandRecordRepository(Path(directory) / "test.db")

            async def exercise() -> None:
                created = await repo.create({
                    "owner_name": "Ramesh Kumar", "khata_number": "KH-101",
                    "status": "complete", "language": "hin",
                    "overall_confidence": 88.5,
                    "confidence": {"overall_confidence": 88.5},
                    "document_url": "/api/v1/documents/x.png",
                })
                self.assertEqual(created["owner_name"], "Ramesh Kumar")
                self.assertEqual(created["confidence"]["overall_confidence"], 88.5)
                self.assertEqual(created["overall_confidence"], 88.5)
                updated = await repo.update(created["id"], {"status": "needs_review"})
                self.assertEqual(updated["status"], "needs_review")
                self.assertEqual(len(await repo.list(limit=10, offset=0)), 1)
                rows = await repo.stats_rows()
                self.assertEqual(rows[0]["language"], "hin")
                await repo.delete(created["id"])
                self.assertEqual(await repo.list(limit=10, offset=0), [])

            asyncio.run(exercise())


class ConfidenceGateTests(unittest.TestCase):
    TEXT = """Owner Name: Rahul Kumar
Father Name: Ramesh Kumar
District: Nainital
Tehsil: Bhimtal
Village: Demo Village
Khata No: KH-1001
Khasra No: 123/2
Area: 2.50 hectare
Land Type: Agricultural"""

    def test_low_confidence_never_completes(self) -> None:
        words = [
            {"text": token, "confidence": 5.0}
            for token in "Rahul Kumar Ramesh Kumar Nainital Bhimtal Demo Village KH-1001 123/2 2.50 hectare Agricultural".split()
        ]
        result = process_raw_ocr_text(self.TEXT, words)
        self.assertTrue(result["validation"]["is_valid"])
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("low_confidence", result["review_reasons"])


class EndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.env = patch.dict(os.environ, {
            "LAND_RECORD_DB_PATH": str(root / "records.db"),
            "LAND_RECORD_DOCUMENT_DIR": str(root / "documents"),
        })
        self.env.start()
        for key in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_ANON_KEY"):
            os.environ.pop(key, None)
        self.client = TestClient(create_app(), raise_server_exceptions=False)

    def tearDown(self) -> None:
        self.env.stop()
        self.directory.cleanup()

    def test_upload_persists_document_record_and_stats(self) -> None:
        response = self.client.post(
            "/api/v1/records/process",
            files={"document": ("sample.png", SAMPLE_IMAGE.read_bytes(), "image/png")},
            data={"language": "eng"},
        )
        self.assertEqual(response.status_code, 201)
        payload = response.json()
        record = payload["record"]
        self.assertEqual(record["owner_name"], "Rahul Kumar")
        self.assertEqual(record["status"], "complete")
        self.assertTrue(record["document_url"].startswith("/api/v1/documents/"))
        self.assertIn("Rahul Kumar", record["raw_ocr_text"])

        # Original document is retained and servable for review.
        document = self.client.get(record["document_url"])
        self.assertEqual(document.status_code, 200)
        self.assertEqual(document.content, SAMPLE_IMAGE.read_bytes())

        # Records list and stats reflect the real saved data.
        listing = self.client.get("/api/v1/records").json()["records"]
        self.assertEqual(len(listing), 1)
        stats = self.client.get("/api/v1/stats").json()
        self.assertEqual(stats["total_records"], 1)
        self.assertEqual(stats["by_status"], {"complete": 1})
        self.assertIsNotNone(stats["average_confidence"])

    def test_hindi_upload_with_language_extracts_correctly(self) -> None:
        response = self.client.post(
            "/api/v1/records/process",
            files={"document": ("hindi.png", HINDI_IMAGE.read_bytes(), "image/png")},
            data={"language": "hin"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["record"]["owner_name"], "अमित शर्मा")
        self.assertEqual(response.json()["record"]["language"], "hin")


if __name__ == "__main__":
    unittest.main()
