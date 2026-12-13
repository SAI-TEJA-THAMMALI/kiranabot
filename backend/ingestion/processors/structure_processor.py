"""Locate bookmarked GST provisions in extracted PDF pages and build parser input.

Input:
  - normalized TOC output from toc_processor.process_toc()
  - PDF extractor output containing a ``pages`` list

Output:
  One document payload per supported Act/Rules document, ready for
  hierarchy_parser.parse_document_hierarchy().

This module uses bookmarks to locate provision starts. It does not infer legal
hierarchy from the prose and does not use an LLM.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _page_number(page: Dict[str, Any]) -> int:
    """Accept the extractor's 1-based physical_page field (or page_number)."""
    value = page.get("physical_page", page.get("page_number"))
    if value is None:
        raise ValueError(f"Page is missing physical_page/page_number: {page!r}")
    return int(value)


def _line_records(pages: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[int, List[int]]]:
    """Flatten page text into lines while retaining each line's source page."""
    records: List[Dict[str, Any]] = []
    page_to_record_indexes: Dict[int, List[int]] = {}

    for page in sorted(pages, key=_page_number):
        page_no = _page_number(page)
        text = str(page.get("content") or "")
        indexes: List[int] = []
        for line_no, line in enumerate(text.splitlines()):
            cleaned = line.strip()
            if not cleaned:
                continue
            indexes.append(len(records))
            records.append({
                "text": cleaned,
                "source_page": page_no,
                "line_number": line_no,
            })
        page_to_record_indexes[page_no] = indexes

    return records, page_to_record_indexes


def _provision_heading_pattern(provision: Dict[str, Any]) -> re.Pattern[str]:
    """Match a provision heading at the start of a line.

    PDFs often omit the word 'Section'/'Rule' from the printed heading, so both
    forms are accepted. The number is escaped to handle values such as 11A.
    """
    number = re.escape(str(provision["provision_number"]))
    kind = "section|sec\\.?" if provision["provision_type"] == "SECTION" else "rule"
    return re.compile(
        rf"^\s*(?:(?:{kind})\s*)?{number}(?![A-Za-z0-9])\s*[.\-–—:)]?\s*",
        re.IGNORECASE,
    )


def _find_provision_start(
    provision: Dict[str, Any],
    page_to_indexes: Dict[int, List[int]],
    records: List[Dict[str, Any]],
) -> Optional[int]:
    """Find the bookmark's provision heading on its recorded physical page."""
    page_no = int(provision["physical_page"])
    indexes = page_to_indexes.get(page_no, [])
    if not indexes:
        return None

    pattern = _provision_heading_pattern(provision)
    # Prefer the exact provision number at the beginning of a line. This avoids
    # accidentally matching references to the same section in body paragraphs.
    for record_index in indexes:
        if pattern.match(records[record_index]["text"]):
            return record_index

    # Some PDFs place the provision number and heading on adjacent lines.
    # In that case, accept a line containing only the provision label.
    label_pattern = re.compile(
        rf"^\s*(?:(?:section|sec\\.?|rule)\s*)?{re.escape(str(provision['provision_number']))}\s*[.\-–—:]?\s*$",
        re.IGNORECASE,
    )
    for record_index in indexes:
        if label_pattern.match(records[record_index]["text"]):
            return record_index

    return None


def _document_end_page(
    document: Dict[str, Any],
    all_documents: List[Dict[str, Any]],
    total_pages: int,
) -> int:
    """Use the next supported document's start page as a boundary when valid."""
    this_start = int(document.get("start_page", 1))
    later_starts = [
        int(other.get("start_page", total_pages + 1))
        for other in all_documents
        if int(other.get("start_page", 0)) > this_start
    ]
    return min(later_starts) - 1 if later_starts else total_pages


def build_document_inputs(
    normalized_toc: Dict[str, Any],
    extracted_pdf: Dict[str, Any],
) -> Dict[str, Any]:
    """Build ``sections`` payloads accepted by parse_document_hierarchy().

    Each section/rule's content is the text from its located heading up to the
    next located provision heading. Every line retains its physical source page.
    Unlocated bookmarks are reported in ``unmatched_provisions`` for review.
    """
    pages = extracted_pdf.get("pages", [])
    if not isinstance(pages, list):
        raise TypeError("extracted_pdf['pages'] must be a list")

    documents = normalized_toc.get("documents", [])
    if not isinstance(documents, list):
        raise TypeError("normalized_toc['documents'] must be a list")

    records, page_to_indexes = _line_records(pages)
    if not records:
        raise ValueError("No extracted text lines found in extracted_pdf['pages']")

    total_pages = int(
        extracted_pdf.get("document_metadata", {}).get("total_pages")
        or normalized_toc.get("total_pages")
        or max(page_to_indexes)
    )

    output_documents: List[Dict[str, Any]] = []
    for document in documents:
        document_id = str(document["document_id"])
        document_title = str(document.get("document_title") or document_id)
        end_page = _document_end_page(document, documents, total_pages)

        located: List[Tuple[int, Dict[str, Any]]] = []
        unmatched: List[Dict[str, Any]] = []
        for provision in document.get("provisions", []):
            start_index = _find_provision_start(provision, page_to_indexes, records)
            if start_index is None:
                unmatched.append({
                    **provision,
                    "reason": "Bookmark heading not found on its recorded physical page.",
                })
            else:
                located.append((start_index, provision))

        located.sort(key=lambda item: item[0])
        sections: List[Dict[str, Any]] = []
        for position, (start_index, provision) in enumerate(located):
            next_start = located[position + 1][0] if position + 1 < len(located) else None
            content_records = []
            for record_index in range(start_index, len(records)):
                record = records[record_index]
                if next_start is not None and record_index >= next_start:
                    break
                if int(record["source_page"]) > end_page:
                    break
                content_records.append({
                    "text": record["text"],
                    "source_page": record["source_page"],
                })

            source_pages = sorted({item["source_page"] for item in content_records})
            sections.append({
                "section_number": provision["provision_number"],
                "title": provision.get("title", ""),
                "provision_type": provision["provision_type"],
                "chapter_number": provision.get("chapter_number"),
                "chapter_title": provision.get("chapter_title"),
                "source_pages": source_pages,
                "content": content_records,
                "amendment_references": [],
                "amendment_notes": [],
            })

        output_documents.append({
            "document_id": document_id,
            "document_title": document_title,
            "document_type": document.get("document_type"),
            "start_page": document.get("start_page"),
            "end_page": end_page,
            "sections": sections,
            "unmatched_provisions": unmatched,
            "unclassified_content": [],
            "unclassified_amendment_blocks": [],
            "amendment_notes": [],
            "statistics": {
                "bookmarked_provisions": len(document.get("provisions", [])),
                "located_provisions": len(sections),
                "unmatched_provisions": len(unmatched),
            },
        })

    return {
        "document_count": len(output_documents),
        "documents": output_documents,
    }


if __name__ == "__main__":
    import json
    from pathlib import Path

   

    BASE_DIR = Path(__file__).resolve().parents[3]
    INGESTION_DIR = BASE_DIR / "backend" / "ingestion"

    toc_path = INGESTION_DIR / "normalized_toc.json"
    extracted_path = INGESTION_DIR / "extracted_document.json"
    output_path = INGESTION_DIR / "document_inputs.json"

    with toc_path.open("r", encoding="utf-8") as file:
        normalized_toc = json.load(file)
    with extracted_path.open("r", encoding="utf-8") as file:
        extracted_pdf = json.load(file)

    result = build_document_inputs(normalized_toc, extracted_pdf)
    output_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Documents prepared: {result['document_count']}")
    for document in result["documents"]:
        stats = document["statistics"]
        print(
            f"{document['document_title']}: "
            f"{stats['located_provisions']}/{stats['bookmarked_provisions']} located, "
            f"{stats['unmatched_provisions']} unmatched"
        )
