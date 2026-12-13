"""Normalize PDF bookmarks (TOC) into legal-document structure metadata.

This module does not extract provision text. It only identifies document roots,
chapter bookmarks, and section/rule bookmarks from a PyMuPDF-style TOC export.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


# Accepts common bookmark forms such as:
#   Section 16. Eligibility ...
#   Section 16 - Eligibility ...
#   Rule 8. Application for registration ...
#   Rule 55A. ...
PROVISION_RE = re.compile(
    # Some bookmarks carry an amendment marker before the actual provision:
    # "49F [Section 11A...", "0F [Rule 3.", etc.
    r"^\s*(?:\d+\s*F\s*)?\[?\s*(section|rule)\s*"
    r"(\d+[A-Za-z]?(?:\([A-Za-z0-9]+\))?)"
    r"\s*[.\-–—:]?\s*(.*?)\s*\]?\s*$",
    re.IGNORECASE,
)

CHAPTER_RE = re.compile(r"^\s*chapter\s+([IVXLCDM]+|\d+)\b\s*[:.\-–—]?\s*(.*?)\s*$", re.I)

# The compilation volume has several Level-1 bookmarks that are not standalone
# Acts/Rules. Keep this allow-list narrow for the first ingestion pass.
LEGAL_ROOT_RE = re.compile(r"\b(act|rules?)\b", re.IGNORECASE)
EXCLUDED_ROOT_RE = re.compile(
    r"content\s*sheet|points\s+to\s+note|blank\s+page", re.IGNORECASE
)


def _clean_title(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _root_kind(title: str) -> Optional[str]:
    """Classify a Level-1 bookmark as ACT or RULES; ignore supplements/front matter."""
    title = _clean_title(title)
    if not title or EXCLUDED_ROOT_RE.search(title):
        return None
    if not LEGAL_ROOT_RE.search(title):
        return None
    if re.search(r"\brules?\b", title, re.IGNORECASE) and not re.search(
        r"\bact\b", title, re.IGNORECASE
    ):
        return "RULES"
    if re.search(r"\bact\b", title, re.IGNORECASE):
        return "ACT"
    return None


def _parse_provision(title: str) -> Optional[Dict[str, str]]:
    match = PROVISION_RE.match(_clean_title(title))
    if not match:
        return None
    kind, number, heading = match.groups()
    return {
        "provision_type": "RULE" if kind.lower() == "rule" else "SECTION",
        "provision_number": number.strip(),
        "title": heading.strip().rstrip(".-–— "),
    }


def _parse_chapter(title: str) -> Optional[Dict[str, str]]:
    match = CHAPTER_RE.match(_clean_title(title))
    if not match:
        return None
    number, heading = match.groups()
    return {"chapter_number": number.strip(), "chapter_title": heading.strip()}


def process_toc(toc_data: Dict[str, Any]) -> Dict[str, Any]:
    """Return supported legal documents and their chapter/provision bookmarks.

    Expected input:
        {"total_pages": 442, "toc_entries": [{"level": 1, "title": ..., 
                                                   "physical_page": 20}, ...]}

    The original TOC index is retained as ``toc_index`` for traceability.
    Physical pages are 1-based, matching the extractor's page metadata.
    """
    entries = toc_data.get("toc_entries", [])
    if not isinstance(entries, list):
        raise TypeError("toc_data['toc_entries'] must be a list")

    documents: List[Dict[str, Any]] = []
    current_document: Optional[Dict[str, Any]] = None
    # Stack contains the most recent bookmark at each level, allowing each
    # provision to inherit its nearest chapter bookmark (if one exists).
    ancestors: Dict[int, Dict[str, Any]] = {}

    for index, raw in enumerate(entries):
        try:
            level = int(raw["level"])
            title = _clean_title(raw["title"])
            page = int(raw["physical_page"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid TOC entry at index {index}: {raw!r}") from exc

        if level < 1 or page < 1:
            raise ValueError(f"Invalid TOC level/page at index {index}: {raw!r}")

        # A new Level-1 bookmark closes the preceding document group.
        if level == 1:
            current_document = None
            ancestors = {0: {"title": title, "level": level, "page": page}}
            kind = _root_kind(title)
            if kind:
                current_document = {
                    "document_id": re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_").upper(),
                    "document_title": title,
                    "document_type": kind,
                    "start_page": page,
                    "toc_index": index,
                    "chapters": [],
                    "provisions": [],
                    "unsupported_entries": [],
                }
                documents.append(current_document)
            continue

        # Update the bookmark ancestry regardless of whether this group is
        # supported; this keeps levels correct when processing later entries.
        ancestors = {depth: node for depth, node in ancestors.items() if depth < level}
        ancestors[level] = {"title": title, "level": level, "page": page}

        if current_document is None:
            continue

        provision = _parse_provision(title)
        if provision:
            chapter = None
            for depth in sorted(ancestors, reverse=True):
                candidate = _parse_chapter(ancestors[depth]["title"])
                if candidate:
                    chapter = candidate
                    break

            current_document["provisions"].append({
                **provision,
                "physical_page": page,
                "toc_index": index,
                "chapter_number": chapter["chapter_number"] if chapter else None,
                "chapter_title": chapter["chapter_title"] if chapter else None,
                "bookmark_level": level,
                "bookmark_title": title,
            })
            continue

        chapter = _parse_chapter(title)
        if chapter:
            current_document["chapters"].append({
                **chapter,
                "physical_page": page,
                "toc_index": index,
                "bookmark_level": level,
            })
        else:
            # Keep non-provision bookmarks for diagnostics; do not silently
            # treat title pages or duplicate Act headings as legal provisions.
            current_document["unsupported_entries"].append({
                "title": title,
                "physical_page": page,
                "toc_index": index,
                "bookmark_level": level,
            })

    # Report groups that looked like Acts/Rules but contained no provision
    # bookmarks. They need a separate fallback strategy or manual review.
    for document in documents:
        document["provision_count"] = len(document["provisions"])
        document["chapter_count"] = len(document["chapters"])
        document["status"] = "READY" if document["provisions"] else "NO_PROVISION_BOOKMARKS"

    return {
        "total_pages": toc_data.get("total_pages"),
        "document_count": len(documents),
        "documents": documents,
        "ignored_level_1_count": sum(
            1 for item in entries
            if int(item.get("level", 0)) == 1 and _root_kind(item.get("title", "")) is None
        ),
    }


if __name__ == "__main__":
    import json
    from pathlib import Path

    from pathlib import Path

    BASE_DIR = Path(__file__).resolve().parents[3]

    input_path = BASE_DIR / "backend" / "ingestion" / "toc.json"
    output_path = BASE_DIR / "backend" / "ingestion" / "normalized_toc.json"
    with input_path.open("r", encoding="utf-8") as file:
        result = process_toc(json.load(file))
    output_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Documents: {result['document_count']}")
    for document in result["documents"]:
        print(
            f"{document['document_title']}: {document['provision_count']} provisions, "
            f"{document['chapter_count']} chapters [{document['status']}]"
        )
