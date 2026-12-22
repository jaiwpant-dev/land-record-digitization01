"""HTTP integration tests for the single FastAPI document-processing endpoint."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from api.main import create_app
from api.schemas.records import LandRecordRead


SAMPLE_IMAGE = PROJECT_ROOT / "sample_documents" / "sample_land_record.png"
ENDPOINT = "/api/v1/records/process"


class FakeRecordService:
    """In-memory stand-in for the Supabase-backed service."""

    def __init__(self) -> None:
        self.created = []

    async def find_duplicates(self, identity):
        return []

    async def audit(self, *args, **kwargs):
        return None

    async def create(self, record):
        self.created.append(record)
        return LandRecordRead(
            id="00000000-0000-0000-0000-000000000001",
            created_at="2026-12-22T00:00:00Z",
            updated_at="2026-12-22T00:00:00Z",
            **record.model_dump(mode="json"),
        )


def pipeline_failure(stage: str, message: str = "forced failure") -> dict:
    return {
        "status": "failed",
        "raw_ocr_text": "",
        "extracted_data": None,
        "normalized_data": None,
        "validation": None,
        "ocr_word_confidences": [],
        "confidence": None,
        "errors": [{"stage": stage, "message": message}],
        "document": None,
        "preprocessing": None,
    }


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = FakeRecordService()
        self.client = TestClient(create_app(land_record_service=self.service), raise_server_exceptions=False)

    def post(self, payload: bytes, filename: str, **form):
        return self.client.post(
            ENDPOINT,
            files={"document": (filename, payload, "application/octet-stream")},
            data=form,
        )

    def test_real_sample_completes_full_pipeline_and_persists(self) -> None:
        response = self.post(SAMPLE_IMAGE.read_bytes(), "land-record.png")
        payload = response.json()
        pipeline = payload["pipeline"]

        self.assertEqual(response.status_code, 201)
        self.assertEqual(pipeline["status"], "complete")
        self.assertEqual(pipeline["document"]["filename"], "land-record.png")
        self.assertNotIn("source_path", pipeline["document"])
        self.assertEqual(pipeline["extracted_data"]["Khata No"], "KH-1001")
        self.assertTrue(pipeline["validation"]["is_valid"])
        self.assertIsNotNone(pipeline["confidence"]["fields"]["khata_number"]["ocr_confidence"])
        self.assertTrue(pipeline["ocr_word_confidences"])
        self.assertEqual(payload["record"]["khata_number"], "KH-1001")
        self.assertIsNone(payload["persistence_error"])
        self.assertEqual(len(self.service.created), 1)

    def test_missing_upload_is_a_client_error(self) -> None:
        response = self.client.post(ENDPOINT, data={})
        self.assertEqual(response.status_code, 422)  # FastAPI request validation

    def test_empty_upload_is_rejected_by_ingestion(self) -> None:
        response = self.post(b"", "empty.png")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["pipeline"]["errors"][0]["stage"], "ingestion")

    def test_unsupported_file_type_is_rejected_before_pipeline_processing(self) -> None:
        with patch("api.services.record_processing_service.process_land_record_document") as pipeline:
            response = self.post(b"GIF89a", "record.gif")
        self.assertEqual(response.status_code, 400)
        pipeline.assert_not_called()

    def test_unsupported_language_is_rejected_before_pipeline_processing(self) -> None:
        with patch("api.services.record_processing_service.process_land_record_document") as pipeline:
            response = self.post(SAMPLE_IMAGE.read_bytes(), "land-record.png", language="urd")
        self.assertEqual(response.status_code, 400)
        pipeline.assert_not_called()

    def test_extension_signature_mismatch_is_rejected_by_ingestion(self) -> None:
        response = self.post(b"\xff\xd8\xff\xe0jpeg-content", "record.png")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["pipeline"]["errors"][0]["stage"], "ingestion")

    def test_corrupt_image_returns_structured_pipeline_failure(self) -> None:
        response = self.post(b"\x89PNG\r\n\x1a\nnot-a-real-png", "corrupt.png")
        payload = response.json()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(payload["pipeline"]["status"], "failed")
        self.assertEqual(payload["pipeline"]["errors"][0]["stage"], "preprocessing")
        # Failed attempts are persisted too, so they stay visible for review.
        self.assertEqual(payload["record"]["status"], "failed")

    def test_ocr_failure_is_returned_as_a_gateway_error(self) -> None:
        with patch(
            "api.services.record_processing_service.process_land_record_document",
            return_value=pipeline_failure("ocr"),
        ):
            response = self.post(SAMPLE_IMAGE.read_bytes(), "land-record.png")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["pipeline"]["errors"][0]["stage"], "ocr")

    def test_needs_review_result_returns_422_and_is_still_persisted(self) -> None:
        result = {
            **pipeline_failure("validation", "khata_number has an invalid format"),
            "status": "needs_review",
            "normalized_data": {"khata_number": "101"},
            "validation": {"is_valid": False, "field_results": {"khata_number": {"status": "invalid"}}},
            "confidence": {"overall": {"confidence": 54.0}},
            "errors": [],
        }
        with patch(
            "api.services.record_processing_service.process_land_record_document",
            return_value=result,
        ):
            response = self.post(SAMPLE_IMAGE.read_bytes(), "land-record.png")
        payload = response.json()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(payload["pipeline"]["status"], "needs_review")
        self.assertIsNotNone(payload["record"])


if __name__ == "__main__":
    unittest.main()
