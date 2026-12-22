"""Phase 4: coordinates, extended stats, server-side export."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from api.main import create_app


SAMPLE_IMAGE = PROJECT_ROOT / "sample_documents" / "sample_land_record.png"


class Phase4Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.env = patch.dict(os.environ, {
            "LAND_RECORD_DB_PATH": str(root / "records.db"),
            "LAND_RECORD_DOCUMENT_DIR": str(root / "documents"),
        })
        self.env.start()
        for key in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_ANON_KEY",
                    "LAND_RECORD_API_KEYS"):
            os.environ.pop(key, None)
        self.client = TestClient(create_app(), raise_server_exceptions=False)
        response = self.client.post(
            "/api/v1/records/process",
            files={"document": ("sample.png", SAMPLE_IMAGE.read_bytes(), "image/png")},
            data={"language": "eng"},
        )
        self.record_id = response.json()["record"]["id"]

    def tearDown(self) -> None:
        self.env.stop()
        self.directory.cleanup()

    def test_coordinates_set_via_review(self) -> None:
        response = self.client.post(
            f"/api/v1/records/{self.record_id}/review",
            json={"action": "approve",
                  "corrections": {"latitude": 29.3919, "longitude": 79.4542}},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["latitude"], 29.3919)
        self.assertEqual(response.json()["longitude"], 79.4542)

    def test_extended_stats(self) -> None:
        stats = self.client.get("/api/v1/stats").json()
        self.assertEqual(stats["total_records"], 1)
        self.assertIn("Nainital", stats["by_district"])
        self.assertEqual(sum(stats["confidence_buckets"].values()), 1)
        self.assertEqual(stats["duplicates_flagged"], 0)

    def test_export_csv_and_json(self) -> None:
        csv_response = self.client.get("/api/v1/export", params={"format": "csv"})
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("text/csv", csv_response.headers["content-type"])
        self.assertIn("Rahul Kumar", csv_response.text)
        self.assertIn("khata_number", csv_response.text.splitlines()[0])

        json_response = self.client.get("/api/v1/export", params={"format": "json"})
        records = json_response.json()["records"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["owner_name"], "Rahul Kumar")


if __name__ == "__main__":
    unittest.main()
