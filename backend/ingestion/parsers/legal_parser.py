"""Parse extracted PDF regions into legal provisions and amendment notes."""

import re
from typing import Any, Dict, Iterable, List, Optional, Pattern, Sequence, Set

from ..extractors.layout_extractor import (
    parse_amendment_notes as _extract_amendment_notes,
    resolve_footnote_continuations,
)
from ..amendments.amendment_extractor import extract_amendment_records


SECTION_HEADING_PATTERN = re.compile(
    r"^\s*Section\s+(\d+[A-Za-z]?)\.\s*(.*)$",
    re.IGNORECASE,
)
RULE_HEADING_PATTERN = re.compile(
    r"^\s*Rule\s+(\d+[A-Za-z]?(?:\([A-Za-z0-9]+\))?)"
    r"(?:\s*[\.\u2013-])?\s*(.*)$",
    re.IGNORECASE,
)
CHAPTER_HEADING_PATTERN = re.compile(
    r"^\s*Chapter\s+([A-Za-z]+|\d+)\b\s*[:.\-\u2013]?\s*(.*)$",
    re.IGNORECASE,
)
ACT_HEADING_PATTERN = re.compile(
    r"^\s*(?:The\s+)?[A-Za-z][A-Za-z\s&()'-]*\s+Act,?\s+\d{4}\b.*$",
    re.IGNORECASE,
)
GST_ACT_TITLE_PATTERN = re.compile(
    r"^\s*(?:The\s+)?(?:Central Goods and Services Tax|"
    r"Integrated Goods and Services Tax|Union Territory Goods and Services Tax|"
    r"Goods and Services Tax \(Compensation to States\))\s+"
    r"(?:Act|Rules),?\s+\d{4}\b",
    re.IGNORECASE,
)
AMENDMENT_MARKER_PATTERN = re.compile(r"(?<!\w)(\d+)\s*\[")

PROVISION_HEADING_PATTERNS = {
    "SECTION": SECTION_HEADING_PATTERN,
    "RULE": RULE_HEADING_PATTERN,
}


def parse_amendment_notes(page_regions: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Reuse the PDF extractor's footnote parsing and preserve its return shape."""
    normalized_regions = [
        {
            **page_data,
            "amendment_notes": page_data.get("amendment_notes", []),
        }
        for page_data in page_regions
    ]
    return _extract_amendment_notes(normalized_regions)


def _get_section_heading(
    line: str,
    heading_pattern: Pattern[str] = SECTION_HEADING_PATTERN,
) -> Optional[Dict[str, str]]:
    """Return a heading's identifier and title when the whole line is a heading."""
    match = heading_pattern.match(line)
    if not match:
        return None
    return {
        "section_number": match.group(1),
        "title": match.group(2).strip(),
    }


def _get_referenced_amendments(content: Sequence[Dict[str, Any]]) -> List[str]:
    references: Set[str] = set()
    for item in content:
        references.update(AMENDMENT_MARKER_PATTERN.findall(item["text"]))
    return sorted(references, key=int)


def _associate_amendments(
    references: Sequence[str],
    amendment_notes: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    reference_set = set(references)
    return [
        note for note in amendment_notes
        if str(note.get("reference", "")) in reference_set
    ]


def parse_legal_document(
    page_regions: Iterable[Dict[str, Any]],
    document_id: str = "GST_DOCUMENT",
    document_title: Optional[str] = None,
    provision_type: str = "SECTION",
    heading_pattern: Optional[Pattern[str]] = None,
) -> Dict[str, Any]:
    """
    Parse provision headings and associate only amendment notes they reference.

    ``heading_pattern`` must expose the identifier and title as capture groups 1
    and 2. Passing a custom pattern allows notification or circular formats to
    be introduced without changing the Act/Rule parsing loop.
    """
    provision_type = provision_type.upper()
    if heading_pattern is None:
        heading_pattern = PROVISION_HEADING_PATTERNS.get(
            provision_type, SECTION_HEADING_PATTERN
        )

    # Resolve layout candidates before they can be mistaken for legal text.
    regions = resolve_footnote_continuations(list(page_regions))
    amendment_result = parse_amendment_notes(regions)
    provisions: List[Dict[str, Any]] = []
    unclassified_content: List[Dict[str, Any]] = []
    current_provision: Optional[Dict[str, Any]] = None
    current_chapter: Optional[Dict[str, str]] = None
    detected_document_title: Optional[str] = None

    for page_data in regions:
        page_number = page_data.get("physical_page")
        for block in page_data.get("main_content", []):
            for raw_line in block.splitlines():
                line = raw_line.strip()
                if not line:
                    continue

                if ACT_HEADING_PATTERN.match(line) and (
                    line == line.upper() or GST_ACT_TITLE_PATTERN.match(line)
                ):
                    detected_document_title = detected_document_title or line
                    continue

                chapter_match = CHAPTER_HEADING_PATTERN.match(line)
                if chapter_match:
                    current_chapter = {
                        "number": chapter_match.group(1),
                        "title": chapter_match.group(2).strip(),
                    }
                    continue

                heading = _get_section_heading(line, heading_pattern)
                if heading:
                    current_provision = {
                        # Stable external identity is separate from hierarchy-node IDs.
                        "provision_id": (
                            f"{document_id}_"
                            f"{'S' if provision_type == 'SECTION' else 'R'}"
                            f"{heading['section_number']}"
                        ),
                        "section_number": heading["section_number"],
                        "provision_type": provision_type,
                        "title": heading["title"],
                        "chapter_number": (
                            current_chapter["number"] if current_chapter else None
                        ),
                        "chapter_title": (
                            current_chapter["title"] if current_chapter else None
                        ),
                        "source_pages": [],
                        "content": [],
                        "amendment_references": [],
                        "amendment_notes": [],
                    }
                    provisions.append(current_provision)

                if current_provision is None:
                    unclassified_content.append({
                        "text": line,
                        "source_page": page_number,
                    })
                    continue

                current_provision["content"].append({
                    "text": line,
                    "source_page": page_number,
                })
                if (
                    page_number
                    and page_number not in current_provision["source_pages"]
                ):
                    current_provision["source_pages"].append(page_number)

    amendment_records = extract_amendment_records(
        amendment_result,
        source_document_id=document_id,
    )

    records_by_reference: Dict[str, List[Dict[str, Any]]] = {}
    for record in amendment_records["records"]:
        records_by_reference.setdefault(record["reference"], []).append(record)

    for provision in provisions:
        references = _get_referenced_amendments(provision["content"])
        provision["amendment_references"] = references
        # Exact printed references drive association; duplicates remain distinct records.
        associated_records = [
            record
            for reference in references
            for record in records_by_reference.get(reference, [])
        ]
        provision["amendment_notes"] = [
            {
                **record,
                "text": record["raw_text"],
                "description": record["normalized_text"],
            }
            for record in associated_records
        ]
        provision["amendment_record_ids"] = [
            record["record_id"] for record in associated_records
        ]

    all_references = {
        reference
        for provision in provisions
        for reference in provision["amendment_references"]
    }
    known_references = set(records_by_reference)
    unmatched_references = sorted(all_references - known_references, key=int)
    referenced_record_ids = {
        record_id
        for provision in provisions
        for record_id in provision["amendment_record_ids"]
    }
    unreferenced_records = [
        record["record_id"]
        for record in amendment_records["records"]
        if record["record_id"] not in referenced_record_ids
    ]

    validation = dict(amendment_records["validation"])
    validation["unmatched_references"] = unmatched_references
    validation["unreferenced_records"] = unreferenced_records
    validation_warnings = list(validation.get("warnings", []))
    validation_warnings.extend(
        f"Amendment reference '{reference}' has no matching footnote."
        for reference in unmatched_references
    )
    validation_warnings.extend(
        f"Amendment record '{record_id}' is not referenced by any provision."
        for record_id in unreferenced_records
    )
    for record in amendment_records["records"]:
        for warning in record["warnings"]:
            validation_warnings.append(f"{record['record_id']}: {warning}")
    validation["warnings"] = list(dict.fromkeys(validation_warnings))

    return {
        "document_id": document_id,
        "document_title": document_title or detected_document_title,
        "sections": provisions,
        "amendment_notes": amendment_result["amendment_notes"],
        "amendment_records": amendment_records["records"],
        "unclassified_amendment_blocks": (
            list({
                (
                    str(block.get("text", "")),
                    str(block.get("source_page", "")),
                    str(block.get("reason", "")),
                ): block
                for block in (
                    amendment_result["unclassified_blocks"]
                    + amendment_records["unclassified_blocks"]
                )
            }.values())
        ),
        "unclassified_content": unclassified_content,
        "validation": validation,
    }


def get_section(
    document_data: Dict[str, Any],
    section_number: str,
) -> Dict[str, Any]:
    """Retrieve a section by its exact identifier."""
    section_number = str(section_number)
    for section in document_data.get("sections", []):
        if section["section_number"] == section_number:
            return section
    raise ValueError(f"Section {section_number} was not found.")
