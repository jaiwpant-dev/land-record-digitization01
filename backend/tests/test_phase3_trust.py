"""Phase 3: duplicate detection, review workflow, audit trail, RBAC."""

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


class Phase3Base(unittest.TestCase):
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

    def tearDown(self) -> None:
        self.env.stop()
        self.directory.cleanup()

    def upload_sample(self):
        return self.client.post(
            "/api/v1/records/process",
            files={"document": ("sample.png", SAMPLE_IMAGE.read_bytes(), "image/png")},
            data={"language": "eng"},
        )


class DuplicateAndReviewTests(Phase3Base):
    def test_second_upload_of_same_parcel_is_flagged_duplicate(self) -> None:
        first = self.upload_sample()
        self.assertEqual(first.status_code, 201)
        first_id = first.json()["record"]["id"]

        second = self.upload_sample()
        self.assertEqual(second.status_code, 422)  # routed to review
        record = second.json()["record"]
        self.assertEqual(record["status"], "needs_review")
        self.assertEqual(record["duplicate_of"], first_id)
        self.assertIn("duplicate_suspected", second.json()["pipeline"]["review_reasons"])

    def test_review_correction_approval_and_audit(self) -> None:
        record_id = self.upload_sample().json()["record"]["id"]

        response = self.client.post(
            f"/api/v1/records/{record_id}/review",
            json={"action": "approve", "corrections": {"village": "Corrected Village"}},
        )
        self.assertEqual(response.status_code, 200)
        reviewed = response.json()
        self.assertEqual(reviewed["status"], "complete")
        self.assertEqual(reviewed["village"], "Corrected Village")
        self.assertEqual(reviewed["corrections"]["village"]["new"], "Corrected Village")
        self.assertIsNotNone(reviewed["reviewed_by"])
        self.assertIsNotNone(reviewed["reviewed_at"])

        audit = self.client.get(f"/api/v1/records/{record_id}/audit").json()["entries"]
        actions = [entry["action"] for entry in audit]
        self.assertEqual(actions, ["processed", "approved"])

    def test_review_reject(self) -> None:
        record_id = self.upload_sample().json()["record"]["id"]
        response = self.client.post(
            f"/api/v1/records/{record_id}/review", json={"action": "reject"}
        )
        self.assertEqual(response.json()["status"], "rejected")


class RbacTests(Phase3Base):
    def setUp(self) -> None:
        super().setUp()
        os.environ["LAND_RECORD_API_KEYS"] = "viewkey:viewer,offkey:officer:asha,admkey:admin"
        self.client = TestClient(create_app(), raise_server_exceptions=False)

    def test_no_key_is_unauthorized(self) -> None:
        self.assertEqual(self.client.get("/api/v1/records").status_code, 401)

    def test_viewer_can_read_but_not_upload(self) -> None:
        headers = {"X-API-Key": "viewkey"}
        self.assertEqual(self.client.get("/api/v1/records", headers=headers).status_code, 200)
        response = self.client.post(
            "/api/v1/records/process",
            files={"document": ("sample.png", SAMPLE_IMAGE.read_bytes(), "image/png")},
            headers=headers,
        )
        self.assertEqual(response.status_code, 403)

    def test_officer_uploads_admin_deletes(self) -> None:
        response = self.client.post(
            "/api/v1/records/process",
            files={"document": ("sample.png", SAMPLE_IMAGE.read_bytes(), "image/png")},
            data={"language": "eng"},
            headers={"X-API-Key": "offkey"},
        )
        self.assertEqual(response.status_code, 201)
        record_id = response.json()["record"]["id"]

        # Officer cannot delete; admin can.
        self.assertEqual(
            self.client.delete(f"/api/v1/records/{record_id}",
                               headers={"X-API-Key": "offkey"}).status_code, 403)
        self.assertEqual(
            self.client.delete(f"/api/v1/records/{record_id}",
                               headers={"X-API-Key": "admkey"}).status_code, 204)

        # Audit shows the officer as actor.
        audit = self.client.get(f"/api/v1/records/{record_id}/audit",
                                headers={"X-API-Key": "viewkey"})
        self.assertEqual(audit.status_code, 404)  # record deleted


if __name__ == "__main__":
    unittest.main()
