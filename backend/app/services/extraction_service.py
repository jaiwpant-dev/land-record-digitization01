"""Layer 4: extract land-record fields from raw OCR text (partial-friendly).

Real documents are messy: labels appear in English, Hindi, or Bengali, and
some fields are simply absent. This layer therefore extracts whatever it can
identify with confidence and reports what is missing, instead of failing the
whole record because one label is absent. It never corrects OCR values;
normalization and validation own their transformations.
"""

import re


CORE_FIELD_LABELS = (
    "Owner Name", "Father Name", "District", "Tehsil", "Village", "Khata No",
    "Khasra No", "Area", "Land Type",
)
OPTIONAL_FIELD_LABELS = ("Survey No", "Mutation No", "Registration No")
FIELD_LABELS = CORE_FIELD_LABELS + OPTIONAL_FIELD_LABELS

# Label aliases across English / Hindi (Devanagari) / Bengali. OCR commonly
# varies case, whitespace and punctuation in English labels; Indic labels are
# matched literally (with optional spacing variants).
_LABEL_PATTERNS = {
    "Owner Name": r"owner[ _\t]+name|मालिक(?:\s*का)?\s*नाम|भूस्वामी(?:\s*का)?\s*नाम|খাতক(?:ের)?\s*নাম|মালিক(?:ের)?\s*নাম",
    "Father Name": r"father(?:[’']s)?[ _\t]+name|पिता(?:\s*का)?\s*नाम|পিতা(?:র)?\s*নাম",
    "District": r"district|जिला|জেলা",
    "Tehsil": r"tehsil|तहसील|তহসিল|থানা",
    "Village": r"village|गाँव|ग्राम|मौजा|গ্রাম|মৌজা",
    "Khata No": r"khata[ _\t]+(?:no|number)\.?|खाता\s*(?:संख्या|नंबर|नं\.?)?|খতিয়ান\s*(?:নম্বর|নং\.?)?|খাতা\s*(?:নম্বর|নং\.?)?",
    "Khasra No": r"khasra[ _\t]+(?:no|number)\.?|खसरा\s*(?:संख्या|नंबर|नं\.?)?|দাগ\s*(?:নম্বর|নং\.?)?",
    "Area": r"area|क्षेत्रफल|रकबा|क्षेत्र|জমির\s*পরিমাণ|পরিমাণ|এলাকা",
    "Land Type": r"land[ _\t]+type|भूमि\s*(?:का)?\s*प्रकार|जमीन\s*(?:का)?\s*प्रकार|জমির\s*ধরন|শ্রেণি",
    "Survey No": r"survey[ _\t]+(?:no|number)\.?|सर्वे\s*(?:संख्या|नंबर|नं\.?)?|জরিপ\s*(?:নম্বর|নং\.?)?",
    "Mutation No": r"mutation[ _\t]+(?:no|number)\.?|दाखिल[-\s]*खारिज\s*(?:संख्या|नंबर|नं\.?)?|নামজারি\s*(?:নম্বর|নং\.?)?",
    "Registration No": r"registration[ _\t]+(?:no|number)\.?|पंजीकरण\s*(?:संख्या|नंबर|नं\.?)?|রেজিস্ট্রেশন\s*(?:নম্বর|নং\.?)?",
}
_LABEL_RE = re.compile(
    r"^\s*(?P<label>" + "|".join(
        f"(?P<f{index}>{pattern})" for index, pattern in enumerate(_LABEL_PATTERNS.values())
    ) + r")\s*(?:(?P<separator>[:\-–—])\s*(?P<value>.*))?$",
    re.IGNORECASE,
)
_LABEL_BY_GROUP = dict(zip((f"f{index}" for index in range(len(FIELD_LABELS))), FIELD_LABELS))
_IGNORED_TRAILING_LINES = {"fictional demonstration data only"}


def _label_and_inline_value(line: str) -> tuple[str, str | None] | None:
    """Return a recognized label and an explicitly inline value, if any."""
    match = _LABEL_RE.fullmatch(line)
    if match is None:
        return None
    field = next((name for group, name in _LABEL_BY_GROUP.items() if match.group(group) is not None), None)
    if field is None:
        return None
    value = match.group("value")
    return field, value.strip() if value and value.strip() else None


def _extract_positional_values(entries: list[tuple[str, str | None, int]], lines: list[str]) -> dict[str, str] | None:
    """Label-block layout: all labels first, then values in the same order."""
    labels = [field for field, _, _ in entries]
    last_label_index = max(index for _, _, index in entries)
    values = [line for line in lines[last_label_index + 1:] if line.casefold() not in _IGNORED_TRAILING_LINES]
    if len(values) < len(labels):
        return None
    return dict(zip(labels, values[:len(labels)]))


def _extract_labeled_values(entries: list[tuple[str, str | None, int]], lines: list[str]) -> dict[str, str]:
    """Extract inline or one-line-after-label values; skip ambiguous fields."""
    result: dict[str, str] = {}
    for position, (field, inline_value, index) in enumerate(entries):
        if field in result:
            continue  # duplicate label: keep the first, reported by caller
        if inline_value is not None:
            result[field] = inline_value
            continue
        next_label = entries[position + 1][2] if position + 1 < len(entries) else len(lines)
        candidates = [line for line in lines[index + 1:next_label] if line.casefold() not in _IGNORED_TRAILING_LINES]
        if len(candidates) == 1:
            result[field] = candidates[0]
        # Zero or multiple candidates: leave the field missing rather than
        # guessing; validation/review will surface it.
    return result


def extract_land_record_fields_detailed(raw_text: str) -> dict:
    """Extract fields plus missing/duplicate diagnostics (partial is fine)."""
    if not isinstance(raw_text, str):
        raise TypeError("Raw OCR text must be a string")
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    entries = [
        (field, value, index)
        for index, line in enumerate(lines)
        if (parsed := _label_and_inline_value(line)) is not None
        for field, value in (parsed,)
    ]
    if not entries:
        raise ValueError("No recognizable land-record field labels found in OCR text")

    found = [field for field, _, _ in entries]
    duplicates = sorted({field for field in found if found.count(field) > 1})

    has_inline_values = any(value is not None for _, value, _ in entries)
    first_label_index = min(index for _, _, index in entries)
    last_label_index = max(index for _, _, index in entries)
    label_block_is_contiguous = all(
        _label_and_inline_value(line) is not None
        for line in lines[first_label_index:last_label_index + 1]
    )
    fields: dict[str, str] | None = None
    if not has_inline_values and label_block_is_contiguous and not duplicates:
        fields = _extract_positional_values(entries, lines)
    if fields is None:
        fields = _extract_labeled_values(entries, lines)

    if not fields:
        raise ValueError("Field labels found but no values could be extracted")

    missing = [label for label in CORE_FIELD_LABELS if label not in fields]
    return {"fields": fields, "missing_fields": missing, "duplicate_labels": duplicates}


def extract_land_record_fields(raw_text: str) -> dict[str, str]:
    """Return whatever labelled fields could be extracted (partial allowed)."""
    return extract_land_record_fields_detailed(raw_text)["fields"]
