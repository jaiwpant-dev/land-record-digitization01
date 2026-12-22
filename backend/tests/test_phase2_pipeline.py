"""Phase 2: partial extraction, Indic labels, regional units, PDF, auto language."""

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.extraction_service import extract_land_record_fields_detailed
from app.services.ocr_pipeline_service import process_land_record_document, process_raw_ocr_text


SAMPLE_IMAGE = PROJECT_ROOT / "sample_documents" / "sample_land_record.png"
HINDI_IMAGE = PROJECT_ROOT / "sample_documents" / "synthetic_hindi_land_record.png"

HINDI_LABELS = """मालिक का नाम: अमित शर्मा
पिता का नाम: राजेश शर्मा
जिला: लखनऊ
तहसील: सरोजिनी नगर
गाँव: बंथरा
खाता संख्या: १०१
खसरा संख्या: ४५/२
क्षेत्रफल: 5 बीघा
भूमि का प्रकार: कृषि"""

BENGALI_LABELS = """মালিকের নাম: অনির্বাণ দত্ত
পিতার নাম: প্রদীপ দত্ত
জেলা: নদিয়া
তহসিল: কৃষ্ণনগর
গ্রাম: বেথুয়াডহরি
খতিয়ান নম্বর: ২০২
দাগ নম্বর: ৭৭/১
জমির পরিমাণ: 3 বিঘা
জমির ধরন: কৃষি"""


class IndicLabelTests(unittest.TestCase):
    def test_hindi_labels_plain_khata_bigha_devanagari_digits(self) -> None:
        result = process_raw_ocr_text(HINDI_LABELS)
        normalized = result["normalized_data"]
        self.assertEqual(normalized["owner_name"], "अमित शर्मा")
        self.assertEqual(normalized["khata_number"], "101")  # plain + Devanagari digits
        self.assertEqual(normalized["khasra_number"], "45/2")
        self.assertEqual(normalized["area"], {"value": "5", "unit": "bigha"})
        self.assertTrue(result["validation"]["is_valid"], result["validation"]["errors"])
        self.assertEqual(result["missing_fields"], [])

    def test_bengali_labels(self) -> None:
        result = process_raw_ocr_text(BENGALI_LABELS)
        normalized = result["normalized_data"]
        self.assertEqual(normalized["owner_name"], "অনির্বাণ দত্ত")
        self.assertEqual(normalized["khata_number"], "202")
        self.assertEqual(normalized["area"]["unit"], "bigha")
        self.assertTrue(result["validation"]["is_valid"], result["validation"]["errors"])


class PartialExtractionTests(unittest.TestCase):
    def test_missing_labels_return_partial_record_for_review(self) -> None:
        result = process_raw_ocr_text(
            "Owner Name: Rahul Kumar\nDistrict: Nainital\nVillage: Demo Village\n"
            "Khata No: 101\nKhasra No: 123/2\nArea: 2.50 hectare"
        )
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("missing_fields", result["review_reasons"])
        self.assertEqual(set(result["missing_fields"]), {"Father Name", "Tehsil", "Land Type"})
        self.assertEqual(result["normalized_data"]["owner_name"], "Rahul Kumar")
        self.assertEqual(result["normalized_data"]["khata_number"], "101")

    def test_no_labels_still_fails_cleanly(self) -> None:
        result = process_raw_ocr_text("some random scanned text without structure")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["stage"], "extraction")

    def test_optional_fields_extracted_when_present(self) -> None:
        detailed = extract_land_record_fields_detailed(
            "Owner Name: Rahul Kumar\nSurvey No: 88\nMutation No: M-12\nRegistration No: REG-2026-5"
        )
        self.assertEqual(detailed["fields"]["Survey No"], "88")
        self.assertEqual(detailed["fields"]["Mutation No"], "M-12")
        self.assertEqual(detailed["fields"]["Registration No"], "REG-2026-5")


class RegionalUnitTests(unittest.TestCase):
    def test_guntha_converts_to_hectares_approx(self) -> None:
        result = process_raw_ocr_text(
            "Owner Name: A B\nFather Name: C D\nDistrict: Pune\nTehsil: Haveli\n"
            "Village: Wagholi\nKhata No: 55\nKhasra No: 9/1\nArea: 10 guntha\nLand Type: Agricultural"
        )
        area = result["normalized_data"]["area"]
        self.assertEqual(area["unit"], "guntha")
        self.assertAlmostEqual(float(area["hectares_approx"]), 0.10117, places=5)
        self.assertTrue(result["validation"]["is_valid"], result["validation"]["errors"])


class PdfAndAutoLanguageTests(unittest.TestCase):
    def test_pdf_multi_page_processing(self) -> None:
        import pymupdf

        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "record.pdf"
            document = pymupdf.open()
            for image in (SAMPLE_IMAGE, HINDI_IMAGE):
                page = document.new_page(width=595, height=842)
                page.insert_image(pymupdf.Rect(40, 40, 555, 700), filename=str(image))
            document.save(pdf_path)

            result = process_land_record_document(str(pdf_path), language="auto")
        self.assertEqual(result["page_count"], 2)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["normalized_data"]["owner_name"], "Rahul Kumar")

    def test_auto_language_detects_hindi(self) -> None:
        result = process_land_record_document(str(HINDI_IMAGE), language="auto")
        self.assertEqual(result["detected_language"], "hin")
        self.assertEqual(result["normalized_data"]["owner_name"], "अमित शर्मा")
        self.assertEqual(result["status"], "complete")


if __name__ == "__main__":
    unittest.main()
