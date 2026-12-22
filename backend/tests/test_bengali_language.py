"""End-to-end Bengali OCR support, preserving the existing English schema."""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from api.main import create_app
from app.services.ocr_pipeline_service import process_land_record_document
from tests.test_api import FakeRecordService


class BengaliLanguageTests(unittest.TestCase):
    def test_bengali_values_complete_the_existing_pipeline(self) -> None:
        sample = PROJECT_ROOT / "sample_documents" / "synthetic_bengali_land_record.png"
        result = process_land_record_document(str(sample), language="ben")

        # Extraction works, but overall confidence is low (<60), so the
        # confidence gate routes it to human review instead of "complete".
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("low_confidence", result["review_reasons"])
        self.assertEqual(result["normalized_data"]["owner_name"], "অনির্বাণ দত্ত")
        self.assertEqual(result["normalized_data"]["tehsil"], "কৃষ্ণনগর")
        self.assertTrue(result["validation"]["is_valid"])

    def test_unknown_language_is_rejected_without_fallback(self) -> None:
        sample = PROJECT_ROOT / "sample_documents" / "synthetic_bengali_land_record.png"
        result = process_land_record_document(str(sample), language="tam")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["stage"], "ocr")

    def test_api_accepts_optional_bengali_language_without_schema_change(self) -> None:
        sample = PROJECT_ROOT / "sample_documents" / "synthetic_bengali_land_record.png"
        client = TestClient(create_app(land_record_service=FakeRecordService()))
        response = client.post(
            "/api/v1/records/process",
            files={"document": (sample.name, sample.read_bytes(), "image/png")},
            data={"language": "ben"},
        )
        payload = response.json()["pipeline"]
        self.assertEqual(response.status_code, 422)  # low confidence -> review
        self.assertEqual(payload["normalized_data"]["owner_name"], "অনির্বাণ দত্ত")
        self.assertIn("confidence", payload)


if __name__ == "__main__":
    unittest.main()
