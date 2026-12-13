"""Normalize extracted footnotes into traceable amendment records."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional

from .amendment_classifier import classify_amendment
from .amendment_models import AmendmentRecord


REFERENCE_PREFIX = re.compile(r"^\s*(\d+)(?:\s+|$)")
AMENDING_INSTRUMENT_PATTERN = re.compile(
    r"\b(?:vide|by|under)\s+"
    r"(?:(?:section|sec\.?)\s+[\w./-]+\s+of\s+)?"
    r"(?P<instrument>"
    r"(?:the\s+)?Finance\s+(?:\(\s*No\.?\s*\d+\s*\)\s*)?Act\s*,?\s*\d{4}"
    r"|(?:the\s+)?(?:CGST|IGST|UTGST)\s+(?:\([^)]*\)\s*)?"
    r"(?:Amendment\s+)?Act\s*,?\s*\d{4}"
    r"|(?:Central\s+)?(?:Tax\s+)?Notification\s+No\.?\s*[\w./-]+"
    r"(?:\s*-\s*[A-Z]{1,5})?"
    r"|Order\s+No\.?\s*[\w./-]+"
    r"(?:\s*-\s*The\s+CGST\s+\([^)]*\)\s+Order\s*,?\s*\d{4})?"
    r"|Ordinance\s+No\.?\s*[\w./-]+"
    r")",
    re.IGNORECASE,
)
MONTH_NAME = (
    r"(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|"
    r"Oct|Nov|Dec)"
)
DATE_VALUE = (
    rf"(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}"
    rf"|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{4}}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH_NAME},?\s+\d{{4}}"
    rf"|{MONTH_NAME}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}})"
)
EFFECTIVE_DATE_PATTERN = re.compile(
    rf"(?P<cue>\bw\s*\.?\s*e\s*\.?\s*f\.?"
    rf"|\bwith\s+effect\s+from\b"
    rf"|\beffective(?:ly)?(?:\s+retrospectively)?\s+from\b"
    rf"|\bbrought\s+into\s+force\s+on\b"
    rf"|\bcomes?\s+into\s+force\s+on\b)"
    rf"\s*[:,-]?\s*(?P<date>{DATE_VALUE})",
    re.IGNORECASE,
)
# Dates elsewhere in a note (for example notification dates) are intentionally
# ignored unless an explicit effective-date cue immediately introduces them.
INCOMPLETE_NOTE_SUFFIX = re.compile(
    r"(?:\bnotification|\bnotified\s+through|\bw\.?\s*e\.?\s*f\.?"
    r"|\bdated|\bsection|\bsec\.?)\s*[.,;:]?$",
    re.IGNORECASE,
)


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _source_pages(note: Dict[str, Any]) -> List[int]:
    pages: List[int] = []
    for page in note.get("source_pages", []) or []:
        try:
            page_number = int(page)
        except (TypeError, ValueError):
            continue
        if page_number not in pages:
            pages.append(page_number)
    return pages


def extract_amending_document(normalized_text: str) -> Optional[str]:
    """Extract the instrument named as the amendment source, not a later citation."""
    match = AMENDING_INSTRUMENT_PATTERN.search(normalized_text)
    if not match:
        return None
    document = _clean_text(match.group("instrument")).rstrip(".,; ")
    if document.lower().startswith("the "):
        document = document[4:]
    return document or None


def _parse_explicit_date(value: str) -> Optional[str]:
    """Parse an explicit day-first/ISO or English-month date as ISO."""
    # Indian source dates are generally day-first; invalid calendar dates fail closed.
    candidate = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", value, flags=re.IGNORECASE)
    candidate = re.sub(r"\s+", " ", candidate.strip()).replace(",", "")
    formats = (
        "%Y-%m-%d",
        "%d.%m.%Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d %B %Y",
        "%d %b %Y",
        "%B %d %Y",
        "%b %d %Y",
    )
    for date_format in formats:
        try:
            return datetime.strptime(candidate, date_format).date().isoformat()
        except ValueError:
            continue
    return None


def extract_effective_date(text: str) -> tuple[Optional[str], Optional[str], List[str]]:
    """Return one explicitly stated effective date, its source phrase, warnings."""
    matches = list(EFFECTIVE_DATE_PATTERN.finditer(text or ""))
    if not matches:
        return None, None, []
    if len(matches) > 1:
        # Do not choose between multiple stated commencement/effective dates.
        return None, None, [
            "Multiple explicit effective-date statements; date left unresolved."
        ]

    match = matches[0]
    source_text = match.group(0).strip()
    parsed = _parse_explicit_date(match.group("date"))
    if parsed is None:
        return None, source_text, [
            f"Explicit effective date is malformed: {source_text}"
        ]
    return parsed, source_text, []


def _unique_record_id(source_document_id: str, reference: str, occurrence: int) -> str:
    base = f"{source_document_id}_NOTE_{reference}"
    return base if occurrence == 1 else f"{base}_{occurrence}"


def extract_amendment_records(
    amendment_result: dict,
    source_document_id: str,
) -> dict:
    """Convert raw amendment notes into validated, structured records."""
    notes = amendment_result.get("amendment_notes", []) or []
    unclassified = [
        dict(block) for block in (amendment_result.get("unclassified_blocks", []) or [])
    ]

    records: List[AmendmentRecord] = []
    reference_counts: Counter[str] = Counter()

    for note in notes:
        if not isinstance(note, dict):
            unclassified.append({
                "text": str(note),
                "source_page": None,
                "reason": "Unexpected amendment-note value type.",
            })
            continue

        raw_text = str(note.get("text", "") or "").strip()
        reference_match = REFERENCE_PREFIX.match(str(note.get("reference") or raw_text))
        reference = str(note.get("reference") or "").strip()
        if not reference and reference_match:
            reference = reference_match.group(1)

        if not reference:
            unclassified.append({
                "text": raw_text,
                "source_page": _source_pages(note)[0] if _source_pages(note) else None,
                "reason": "Missing amendment reference number.",
            })
            continue

        reference_counts[reference] += 1
        occurrence = reference_counts[reference]
        normalized = _clean_text(raw_text)
        prefix = REFERENCE_PREFIX.match(normalized)
        if prefix and prefix.group(1) == reference:
            normalized = normalized[prefix.end():].strip()

        warnings: List[str] = []
        if not raw_text:
            unclassified.append({
                "text": "",
                "source_page": None,
                "reason": "Empty amendment text.",
            })
            continue
        if not normalized:
            warnings.append("Amendment text is empty after removing the reference.")
        if INCOMPLETE_NOTE_SUFFIX.search(raw_text.rstrip()):
            warnings.append(
                "Amendment note may be incomplete; a continuation could be missing."
            )

        operation, possible_operations = classify_amendment(normalized)
        if operation == "UNKNOWN":
            warnings.append("Amendment operation could not be classified conservatively.")
        if len(possible_operations) > 1:
            warnings.append(
                "Multiple possible operations detected; manual review is required."
            )

        amending_document = extract_amending_document(normalized)
        if amending_document is None:
            warnings.append("Amending document could not be identified reliably.")

        effective_from, effective_date_source_text, date_warnings = (
            extract_effective_date(raw_text)
        )
        warnings.extend(date_warnings)

        pages = _source_pages(note)
        if not pages:
            warnings.append("No source pages were preserved.")

        records.append(AmendmentRecord(
            record_id=_unique_record_id(source_document_id, reference, occurrence),
            reference=reference,
            source_document_id=source_document_id,
            raw_text=raw_text,
            normalized_text=normalized,
            operation=operation,
            amending_document=amending_document,
            effective_from=effective_from,
            effective_date_source_text=effective_date_source_text,
            source_pages=pages,
            source_blocks=[
                dict(block) for block in (note.get("source_blocks", []) or [])
            ],
            warnings=warnings,
        ))

    duplicate_references = sum(
        1 for count in reference_counts.values() if count > 1
    )
    duplicate_warnings = [
        f"Duplicate amendment reference '{reference}' occurs {count} times."
        for reference, count in reference_counts.items()
        if count > 1
    ]
    validation_warnings = list(duplicate_warnings)
    validation_warnings.extend(
        f"{record.record_id}: {warning}"
        for record in records
        for warning in record.warnings
    )
    validation_warnings.extend(
        block.get("reason")
        or f"Unclassified amendment text preserved: {block.get('text', '')}"
        for block in unclassified
    )

    classified = sum(record.operation != "UNKNOWN" for record in records)
    unknown_operations = len(records) - classified
    return {
        "source_document_id": source_document_id,
        "records": [record.to_dict() for record in records],
        "unclassified_blocks": unclassified,
        "validation": {
            "total_notes": len(notes),
            "classified": classified,
            "unclassified": len(unclassified) + unknown_operations,
            "unclassified_blocks": len(unclassified),
            "unknown_operations": unknown_operations,
            "duplicate_references": duplicate_references,
            "duplicate_associations": 0,
            "warnings": list(dict.fromkeys(validation_warnings)),
        },
    }
