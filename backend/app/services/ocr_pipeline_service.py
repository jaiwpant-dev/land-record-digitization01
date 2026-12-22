"""Orchestrate the single-record land-record OCR pipeline.

Evidence from each layer stays separate. Extraction is partial-friendly:
missing fields route the record to human review with the extracted fields
intact, instead of failing the whole document. PDFs are rendered page by
page; language="auto" tries each supported language and keeps the best
extraction.
"""

import tempfile
from pathlib import Path
from typing import Any

from app.services.confidence_service import calculate_field_confidence
from app.services.document_ingestion_service import MAX_PDF_PAGES, ingest_document
from app.services.extraction_service import FIELD_LABELS, extract_land_record_fields_detailed
from app.services.normalization_service import normalize_land_record
from app.services.validation_service import validate_land_record


def _failure(raw_ocr_text: str, stage: str, message: str) -> dict[str, Any]:
    """Return a consistent, non-destructive failed pipeline result."""
    return {
        "status": "failed",
        "raw_ocr_text": raw_ocr_text,
        "extracted_data": None,
        "normalized_data": None,
        "validation": None,
        "ocr_word_confidences": [],
        "confidence": None,
        "review_reasons": [],
        "missing_fields": [],
        "errors": [{"stage": stage, "message": message}],
    }


def _contains_multiple_records(raw_ocr_text: str) -> bool:
    """Detect repeated exact English labels (multi-record documents)."""
    lines = [line.strip() for line in raw_ocr_text.splitlines() if line.strip()]
    return any(lines.count(f"{label}:") > 1 for label in FIELD_LABELS)


def process_raw_ocr_text(
    raw_ocr_text: str, ocr_word_confidences: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Parse, normalize, and validate raw OCR text for one land record.

    Partial extraction is a first-class outcome: whatever fields were found
    are returned, missing core fields are listed, and the record goes to
    human review. Only a document with no recognizable fields fails.
    """
    if not isinstance(raw_ocr_text, str):
        raise TypeError("Raw OCR text must be a string")
    if not raw_ocr_text.strip():
        return _failure(raw_ocr_text, "ocr", "OCR produced no text")
    if _contains_multiple_records(raw_ocr_text):
        return _failure(
            raw_ocr_text,
            "extraction",
            "Multiple land-record label groups are not supported by the single-record parser",
        )

    try:
        detailed = extract_land_record_fields_detailed(raw_ocr_text)
    except (TypeError, ValueError) as exc:
        return _failure(raw_ocr_text, "extraction", str(exc))
    extracted_data = detailed["fields"]
    missing_fields = detailed["missing_fields"]

    try:
        normalized_data = normalize_land_record(extracted_data)
    except (TypeError, ValueError) as exc:
        return _failure(raw_ocr_text, "normalization", str(exc))

    try:
        validation = validate_land_record(normalized_data)
    except (TypeError, ValueError) as exc:
        return _failure(raw_ocr_text, "validation", str(exc))

    try:
        confidence = calculate_field_confidence(
            extracted_data, normalized_data, validation, ocr_word_confidences
        )
    except (TypeError, ValueError) as exc:
        return _failure(raw_ocr_text, "confidence", str(exc))

    # Confidence gate: "complete" requires validation to pass, all core
    # fields present, and overall confidence available and at least 60.
    overall_confidence = confidence.get("overall_confidence")
    review_reasons: list[str] = []
    if missing_fields:
        review_reasons.append("missing_fields")
    if not validation["is_valid"]:
        review_reasons.append("validation_failed")
    if overall_confidence is None:
        review_reasons.append("confidence_unavailable")
    elif overall_confidence < 60:
        review_reasons.append("low_confidence")

    return {
        "status": "needs_review" if review_reasons else "complete",
        "review_reasons": review_reasons,
        "missing_fields": missing_fields,
        "duplicate_labels": detailed["duplicate_labels"],
        "raw_ocr_text": raw_ocr_text,
        "extracted_data": extracted_data,
        "normalized_data": normalized_data,
        "validation": validation,
        "ocr_word_confidences": ocr_word_confidences or [],
        "confidence": confidence,
        "errors": [],
    }


def _ocr_image(image_path: str, language: str) -> dict[str, Any]:
    """OCR one image (with preprocessing) and run the text pipeline."""
    try:
        from app.services.ocr_service import OcrProcessingError, extract_ocr_result_from_image
        from app.services.preprocessing_service import preprocess_image
    except ImportError as exc:
        return {**_failure("", "ocr", f"OCR dependencies are unavailable: {exc}"), "preprocessing": None}

    try:
        preprocessing = preprocess_image(image_path)
    except (FileNotFoundError, RuntimeError, ValueError, OSError) as exc:
        return {**_failure("", "preprocessing", str(exc)), "preprocessing": None}

    try:
        ocr_result = extract_ocr_result_from_image(
            preprocessing["processed_path"], language=language
        )
    except OcrProcessingError as exc:
        result = _failure(exc.raw_text, "ocr", str(exc))
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        result = _failure("", "ocr", str(exc))
    else:
        result = process_raw_ocr_text(ocr_result["raw_text"], ocr_result["word_confidences"])
    finally:
        Path(preprocessing["processed_path"]).unlink(missing_ok=True)

    result["preprocessing"] = {
        key: value for key, value in preprocessing.items() if key != "processed_path"
    }
    return result


def _score(result: dict[str, Any]) -> tuple[int, float]:
    """Rank auto-language attempts: fields found first, then confidence."""
    fields = result.get("extracted_data") or {}
    confidence = (result.get("confidence") or {}).get("overall_confidence") or 0.0
    return (len(fields), float(confidence))


def _process_image_auto(image_path: str) -> dict[str, Any]:
    """Try each language; keep the attempt extracting the most, best."""
    best: dict[str, Any] | None = None
    best_language = "eng"
    for language in ("eng", "hin", "ben"):
        result = _ocr_image(image_path, language)
        if best is None or _score(result) > _score(best):
            best, best_language = result, language
        if _score(result)[0] >= 9 and _score(result)[1] >= 60:
            break  # good enough; skip remaining OCR passes
    assert best is not None
    best["detected_language"] = best_language
    return best


def _render_pdf_pages(pdf_path: str) -> list[str]:
    """Render PDF pages to temporary PNGs at 200 DPI for OCR."""
    import pymupdf

    pages: list[str] = []
    with pymupdf.open(pdf_path) as document:
        if document.page_count > MAX_PDF_PAGES:
            raise ValueError(
                f"PDF has {document.page_count} pages; the limit is {MAX_PDF_PAGES}"
            )
        for page in document:
            pixmap = page.get_pixmap(dpi=200)
            with tempfile.NamedTemporaryFile(
                prefix="land-record-page-", suffix=".png", delete=False
            ) as temporary:
                temporary.write(pixmap.tobytes("png"))
                pages.append(temporary.name)
    return pages


def _process_pdf(pdf_path: str, language: str) -> dict[str, Any]:
    try:
        page_images = _render_pdf_pages(pdf_path)
    except Exception as exc:  # corrupt/encrypted PDF, page limit, etc.
        return {**_failure("", "ingestion", f"PDF could not be read: {exc}"), "preprocessing": None}

    try:
        page_results = [
            _process_image_auto(page) if language == "auto" else _ocr_image(page, language)
            for page in page_images
        ]
    finally:
        for page in page_images:
            Path(page).unlink(missing_ok=True)

    if not page_results:
        return {**_failure("", "ingestion", "PDF contains no pages"), "preprocessing": None}

    # The record is the best-scoring page; all pages' raw text is retained.
    best = max(page_results, key=_score)
    best["raw_ocr_text"] = "\n\n".join(
        result.get("raw_ocr_text", "") for result in page_results
    ).strip()
    best["page_count"] = len(page_results)
    return best


def process_land_record_image(image_path: str, language: str = "eng") -> dict[str, Any]:
    """Run OCR + downstream pipeline on one image (no ingestion checks)."""
    if language == "auto":
        return _process_image_auto(image_path)
    return _ocr_image(image_path, language)


def process_land_record_document(document_path: str, language: str = "eng") -> dict[str, Any]:
    """Ingest, then OCR an image or PDF land-record document."""
    ingestion = ingest_document(document_path)
    if ingestion["status"] != "accepted":
        return {
            **_failure("", "ingestion", ingestion["errors"][0]["message"]),
            "document": None,
            "preprocessing": None,
        }

    document = ingestion["document"]
    if document["format"] == "pdf":
        result = _process_pdf(document["source_path"], language)
        document["page_count"] = result.get("page_count")
    elif language == "auto":
        result = _process_image_auto(document["source_path"])
    else:
        result = _ocr_image(document["source_path"], language)

    result["document"] = document
    result.setdefault("preprocessing", None)
    if language == "auto" and "detected_language" not in result:
        result["detected_language"] = None
    return result
