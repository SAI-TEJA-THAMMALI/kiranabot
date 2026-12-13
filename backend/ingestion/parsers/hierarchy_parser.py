"""Build a context-aware, flattened legal provision hierarchy."""

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


SUBSECTION_PATTERN = re.compile(r"^\s*\((\d+)\)\s*(.*)$")
PARENTHETICAL_PATTERN = re.compile(r"^\s*\(([A-Za-z]+)\)\s*(.*)$")
ROMAN_PATTERN = re.compile(r"^[ivxlcdm]+$", re.IGNORECASE)
EXPLANATION_PATTERN = re.compile(
    r"^\s*(Explanation(?:\s+\d+)?)(?:\s*[.-]+)?\s*(.*)$",
    re.IGNORECASE,
)
PROVISO_PATTERN = re.compile(
    r"^\s*(Provided(?:\s+further|\s+also)?\s+that)\s*(.*)$",
    re.IGNORECASE,
)
EXCEPTION_PATTERN = re.compile(
    r"^\s*(Exception(?:\s+\d+)?)(?:\s*[.:]|\s+)?\s*(.*)$",
    re.IGNORECASE,
)
ILLUSTRATION_PATTERN = re.compile(
    r"^\s*(Illustration(?:\s+\d+)?)(?:\s*[.:]|\s+)?\s*(.*)$",
    re.IGNORECASE,
)
AMENDMENT_PREFIX_PATTERN = re.compile(r"^\s*\d+\s*\[(?=\s*(?:\(|Explanation))", re.I)
HEADING_PATTERN = re.compile(
    r"^\s*(?:Section|Rule)\s+\d+[A-Za-z]?(?:\([A-Za-z0-9]+\))?"
    r"\s*[\.\u2013-]?\s*.*$",
    re.IGNORECASE,
)
SPECIAL_PATTERNS = (
    ("EXPLANATION", EXPLANATION_PATTERN),
    ("PROVISO", PROVISO_PATTERN),
    ("EXCEPTION", EXCEPTION_PATTERN),
    ("ILLUSTRATION", ILLUSTRATION_PATTERN),
)
VALID_NODE_TYPES = {
    "ACT", "CHAPTER", "SECTION", "RULE", "SUBSECTION", "SUBRULE",
    "CLAUSE", "SUBCLAUSE", "EXPLANATION", "PROVISO", "EXCEPTION",
    "ILLUSTRATION",
}
ALLOWED_PARENT_TYPES = {
    "CHAPTER": {"ACT"},
    "SECTION": {"ACT", "CHAPTER"},
    "RULE": {"ACT", "CHAPTER"},
    "SUBSECTION": {"SECTION"},
    "SUBRULE": {"RULE"},
    "CLAUSE": {"SECTION", "RULE", "SUBSECTION", "SUBRULE"},
    "SUBCLAUSE": {
        "CLAUSE", "SUBSECTION", "SUBRULE", "EXPLANATION", "PROVISO",
        "EXCEPTION", "ILLUSTRATION",
    },
    "EXPLANATION": {
        "SECTION", "RULE", "SUBSECTION", "SUBRULE", "CLAUSE", "SUBCLAUSE",
        "EXPLANATION", "PROVISO", "EXCEPTION", "ILLUSTRATION",
    },
    "PROVISO": {
        "SECTION", "RULE", "SUBSECTION", "SUBRULE", "CLAUSE", "SUBCLAUSE",
        "EXPLANATION", "PROVISO", "EXCEPTION", "ILLUSTRATION",
    },
    "EXCEPTION": {
        "SECTION", "RULE", "SUBSECTION", "SUBRULE", "CLAUSE", "SUBCLAUSE",
        "EXPLANATION", "PROVISO", "EXCEPTION", "ILLUSTRATION",
    },
    "ILLUSTRATION": {
        "SECTION", "RULE", "SUBSECTION", "SUBRULE", "CLAUSE", "SUBCLAUSE",
        "EXPLANATION", "PROVISO", "EXCEPTION", "ILLUSTRATION",
    },
}


def _page_list(values: Iterable[Any]) -> List[Any]:
    """Keep first-seen page order while removing duplicate page references."""
    result: List[Any] = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _create_node(
    node_id: str,
    parent_id: Optional[str],
    node_type: str,
    identifier: str,
    text: str,
    source_pages: Iterable[Any],
) -> Dict[str, Any]:
    return {
        "id": node_id,
        "parent_id": parent_id,
        "type": node_type,
        "identifier": identifier,
        "title": "",
        "text": text.strip(),
        "source_pages": _page_list(source_pages),
    }


def _append_text(node: Dict[str, Any], text: str, source_page: Any) -> None:
    """Append a PDF continuation line and retain its physical page provenance."""
    text = text.strip()
    if text:
        node["text"] = (node["text"] + " " + text).strip()
    if source_page and source_page not in node["source_pages"]:
        node["source_pages"].append(source_page)


def _stable_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip().lower()).strip("-")
    return token or "unnumbered"


def _normalize_line(line: str) -> str:
    return AMENDMENT_PREFIX_PATTERN.sub("", line, count=1).strip()


def _next_alpha(identifier: str) -> Optional[str]:
    if len(identifier) == 1 and identifier.isalpha() and identifier.islower():
        return chr(ord(identifier) + 1) if identifier < "z" else None
    return None


def _node_pages(section_data: Dict[str, Any]) -> List[Any]:
    pages = list(section_data.get("source_pages", []))
    for item in section_data.get("content", []):
        page = item.get("source_page")
        if page:
            pages.append(page)
    return _page_list(pages)


def parse_section_hierarchy(
    section_data: Dict[str, Any],
    document_id: str = "GST_DOCUMENT",
) -> Dict[str, Any]:
    """Convert one parsed section or rule into flat nodes and HAS_CHILD edges."""
    identifier = str(section_data.get("section_number", "")).strip()
    provision_type = str(section_data.get("provision_type", "SECTION")).upper()
    if provision_type not in ("SECTION", "RULE"):
        provision_type = "SECTION"

    root_id = f"{document_id}:{provision_type}:{identifier}"
    title = str(section_data.get("title", "")).strip()
    root = _create_node(
        root_id,
        None,
        provision_type,
        identifier,
        title,
        _node_pages(section_data),
    )
    root["title"] = title
    # Carry the parser's stable provision identity alongside the graph node ID.
    root["provision_id"] = section_data.get("provision_id", root_id)
    root["amendment_references"] = list(
        section_data.get("amendment_references", [])
    )
    root["amendment_notes"] = list(section_data.get("amendment_notes", []))

    nodes = [root]
    relationships: List[Dict[str, str]] = []
    unclassified_text: List[Dict[str, Any]] = []
    occurrence_counts: Dict[Tuple[str, str, str], int] = {}

    current_subsection: Optional[Dict[str, Any]] = None
    current_clause: Optional[Dict[str, Any]] = None
    current_subclause: Optional[Dict[str, Any]] = None
    current_special: Optional[Dict[str, Any]] = None
    current_node = root

    def add_node(
        node_type: str,
        node_identifier: str,
        text: str,
        page: Any,
        parent: Dict[str, Any],
    ) -> Dict[str, Any]:
        token = _stable_token(node_identifier)
        key = (parent["id"], node_type, token)
        occurrence = occurrence_counts.get(key, 0) + 1
        occurrence_counts[key] = occurrence
        path_segment = f"{node_type}:{token}"
        if occurrence > 1:
            path_segment += f":{occurrence}"
        node_id = f"{parent['id']}/{path_segment}"
        node = _create_node(
            node_id,
            parent["id"],
            node_type,
            node_identifier,
            text,
            [page] if page else [],
        )
        nodes.append(node)
        relationships.append({
            "source_id": parent["id"],
            "target_id": node_id,
            "type": "HAS_CHILD",
        })
        return node

    for item in section_data.get("content", []):
        original_line = str(item.get("text", "")).strip()
        page = item.get("source_page")
        if not original_line:
            continue
        if HEADING_PATTERN.match(original_line):
            continue

        line = _normalize_line(original_line)
        match = SUBSECTION_PATTERN.match(line)
        if match:
            node_identifier, text = match.groups()
            node_type = "SUBRULE" if provision_type == "RULE" else "SUBSECTION"
            current_subsection = add_node(
                node_type, node_identifier, text, page, root
            )
            current_node = current_subsection
            current_clause = None
            current_subclause = None
            current_special = None
            continue

        special_match = None
        special_type = None
        for candidate_type, pattern in SPECIAL_PATTERNS:
            special_match = pattern.match(line)
            if special_match:
                special_type = candidate_type
                break
        if special_match and special_type:
            containing_node = (
                current_clause
                or current_subsection
                or root
            )
            label, text = special_match.groups()
            current_special = add_node(
                special_type,
                label.rstrip("."),
                text,
                page,
                containing_node,
            )
            current_node = current_special
            current_subclause = None
            continue

        match = PARENTHETICAL_PATTERN.match(line)
        if match:
            marker, text = match.groups()
            marker = marker.strip()
            marker_lower = marker.lower()
            roman_candidate = bool(ROMAN_PATTERN.fullmatch(marker_lower))
            expected_next_clause = (
                _next_alpha(current_clause["identifier"])
                if current_clause
                else None
            )
            is_subclause = roman_candidate and (
                current_node.get("type") == "EXPLANATION"
                or current_node.get("type") in (
                    "PROVISO", "EXCEPTION", "ILLUSTRATION"
                )
                or (
                    current_node.get("type") == "SUBCLAUSE"
                )
                or (
                    current_clause is not None
                    and marker_lower == "i"
                    and marker_lower != expected_next_clause
                )
                or (
                    current_clause is not None
                    and len(marker_lower) > 1
                )
            )

            if is_subclause:
                if (
                    current_special
                    and current_special.get("type") in (
                        "EXPLANATION", "PROVISO", "EXCEPTION", "ILLUSTRATION"
                    )
                ):
                    parent = current_special
                elif current_node.get("type") == "SUBCLAUSE":
                    parent_id = current_node["parent_id"]
                    parent = next(node for node in nodes if node["id"] == parent_id)
                else:
                    parent = current_clause or current_subsection or root
                current_subclause = add_node(
                    "SUBCLAUSE", marker_lower, text, page, parent
                )
                current_node = current_subclause
                current_special = None
                continue

            if roman_candidate and not current_clause and len(marker_lower) > 1:
                unclassified_text.append({
                    "text": original_line,
                    "source_page": page,
                    "reason": "Roman marker has no clear containing clause.",
                })

            parent = current_subsection or root
            current_clause = add_node(
                "CLAUSE", marker_lower, text, page, parent
            )
            current_node = current_clause
            current_subclause = None
            current_special = None
            continue

        if original_line.startswith("(") and ")" in original_line:
            unclassified_text.append({
                "text": original_line,
                "source_page": page,
                "reason": "Parenthetical marker is not a recognized hierarchy identifier.",
            })

        _append_text(current_node, original_line, page)

    references = root["amendment_references"]
    notes = root["amendment_notes"]
    validation = validate_hierarchy(
        nodes,
        relationships,
        amendment_references=references,
        amendment_notes=notes,
        unclassified_text=unclassified_text,
    )
    return {
        "section": root,
        "nodes": nodes,
        "relationships": relationships,
        "unclassified_text": unclassified_text,
        "validation": validation,
    }


def validate_hierarchy(
    nodes: Sequence[Dict[str, Any]],
    relationships: Sequence[Dict[str, Any]],
    amendment_references: Optional[Sequence[str]] = None,
    amendment_notes: Optional[Sequence[Dict[str, Any]]] = None,
    unclassified_text: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Return structural errors and preservation/coverage warnings."""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for node in nodes:
        node_id = node.get("id")
        if node_id:
            counts[node_id] = counts.get(node_id, 0) + 1
    duplicate_ids = {node_id for node_id, count in counts.items() if count > 1}
    for node_id in sorted(duplicate_ids):
        errors.append({
            "code": "DUPLICATE_NODE_ID",
            "message": f"Node ID {node_id!r} occurs more than once.",
        })

    node_by_id = {
        node["id"]: node for node in nodes if node.get("id")
    }
    valid_ids = set(node_by_id)
    for index, node in enumerate(nodes):
        node_id = node.get("id")
        if not node_id:
            errors.append({
                "code": "MISSING_NODE_ID",
                "message": f"Node at index {index} has no identifier.",
            })
        if not node.get("type") or node.get("type") not in VALID_NODE_TYPES:
            errors.append({
                "code": "INVALID_NODE_TYPE",
                "message": f"Node {node_id or index!r} has an invalid type.",
            })
        if not str(node.get("identifier", "")).strip():
            errors.append({
                "code": "MISSING_PROVISION_IDENTIFIER",
                "message": f"Node {node_id or index!r} has no provision identifier.",
            })
        if not str(node.get("text", "")).strip():
            errors.append({
                "code": "EMPTY_LEGAL_TEXT",
                "message": f"Node {node_id or index!r} has no legal text.",
            })

        pages = node.get("source_pages")
        if not isinstance(pages, list) or not pages:
            errors.append({
                "code": "MISSING_SOURCE_PAGES",
                "message": f"Node {node_id or index!r} has no source pages.",
            })
        elif any(
            not isinstance(page, int) or isinstance(page, bool) or page < 1
            for page in pages
        ):
            errors.append({
                "code": "INVALID_SOURCE_PAGE",
                "message": f"Node {node_id or index!r} has invalid source page data.",
            })

        parent_id = node.get("parent_id")
        if parent_id is not None and parent_id not in valid_ids:
            errors.append({
                "code": "MISSING_PARENT",
                "message": f"Node {node_id or index!r} refers to missing parent {parent_id!r}.",
            })
        elif parent_id is not None:
            parent_type = node_by_id[parent_id].get("type")
            allowed_parents = ALLOWED_PARENT_TYPES.get(node.get("type"), set())
            if parent_type not in allowed_parents:
                errors.append({
                    "code": "INVALID_PARENT_TYPE",
                    "message": (
                        f"Node {node_id or index!r} of type {node.get('type')!r} "
                        f"cannot be parented by {parent_type!r}."
                    ),
                })

    seen_relationships: Set[Tuple[str, str, str]] = set()
    relationship_pairs = {
        (relationship.get("source_id"), relationship.get("target_id"))
        for relationship in relationships
    }
    for node in nodes:
        parent_id = node.get("parent_id")
        if parent_id is not None and (parent_id, node.get("id")) not in relationship_pairs:
            errors.append({
                "code": "MISSING_PARENT_RELATIONSHIP",
                "message": (
                    f"Node {node.get('id')!r} has parent {parent_id!r} "
                    "without a matching HAS_CHILD relationship."
                ),
            })

    for relationship in relationships:
        source_id = relationship.get("source_id")
        target_id = relationship.get("target_id")
        relation_type = relationship.get("type")
        edge = (source_id, target_id, relation_type)
        if source_id not in valid_ids or target_id not in valid_ids:
            errors.append({
                "code": "INVALID_RELATIONSHIP_ENDPOINT",
                "message": f"Relationship {edge!r} refers to a missing node.",
            })
            continue
        target = node_by_id[target_id]
        if relation_type != "HAS_CHILD" or target.get("parent_id") != source_id:
            errors.append({
                "code": "INVALID_HIERARCHY_RELATIONSHIP",
                "message": f"Relationship {edge!r} does not match the node parent.",
            })
        if edge in seen_relationships:
            errors.append({
                "code": "DUPLICATE_RELATIONSHIP",
                "message": f"Relationship {edge!r} occurs more than once.",
            })
        seen_relationships.add(edge)

    note_references = {
        str(note.get("reference"))
        for note in (amendment_notes or [])
        if note.get("reference") is not None
    }
    for reference in amendment_references or []:
        if str(reference) not in note_references:
            warnings.append({
                "code": "UNRESOLVED_AMENDMENT_REFERENCE",
                "message": f"Amendment reference {reference!r} has no extracted note.",
            })

    for item in unclassified_text or []:
        warnings.append({
            "code": "UNCLASSIFIED_TEXT",
            "message": item.get("reason", "Text was preserved without classification."),
            "text": item.get("text", ""),
            "source_page": item.get("source_page"),
        })

    return {"errors": errors, "warnings": warnings}


def parse_document_hierarchy(document_data: Dict[str, Any]) -> Dict[str, Any]:
    """Parse every provision in a legal document and validate the combined graph."""
    document_id = document_data["document_id"]
    section_data_list = document_data.get("sections", [])
    document_pages = _page_list(
        page
        for section in section_data_list
        for page in _node_pages(section)
    )
    act_node = _create_node(
        f"{document_id}:ACT",
        None,
        "ACT",
        document_id,
        str(document_data.get("document_title") or document_id),
        document_pages,
    )
    act_node["title"] = str(document_data.get("document_title") or "")
    all_nodes: List[Dict[str, Any]] = [act_node]
    all_relationships: List[Dict[str, Any]] = []
    parsed_sections: List[Dict[str, Any]] = []
    unclassified_text: List[Dict[str, Any]] = [
        {
            **item,
            "reason": "Text occurs outside a recognized provision.",
        }
        for item in document_data.get("unclassified_content", [])
    ]
    unclassified_text.extend(
        {
            **item,
            "reason": "Amendment footnote could not be classified.",
        }
        for item in document_data.get("unclassified_amendment_blocks", [])
    )
    chapter_nodes: Dict[str, Dict[str, Any]] = {}

    for section_data in section_data_list:
        result = parse_section_hierarchy(section_data, document_id)
        section_root = result["section"]
        chapter_number = section_data.get("chapter_number")
        if chapter_number is not None:
            chapter_key = str(chapter_number)
            chapter_node = chapter_nodes.get(chapter_key)
            if chapter_node is None:
                chapter_title = str(section_data.get("chapter_title") or "")
                chapter_node = _create_node(
                    f"{act_node['id']}/CHAPTER:{_stable_token(chapter_key)}",
                    act_node["id"],
                    "CHAPTER",
                    chapter_key,
                    chapter_title,
                    [],
                )
                chapter_node["title"] = chapter_title
                chapter_nodes[chapter_key] = chapter_node
                all_nodes.append(chapter_node)
                all_relationships.append({
                    "source_id": act_node["id"],
                    "target_id": chapter_node["id"],
                    "type": "HAS_CHILD",
                })
            chapter_node["source_pages"] = _page_list(
                chapter_node["source_pages"] + _node_pages(section_data)
            )
            parent_node = chapter_node
        else:
            parent_node = act_node

        section_root["parent_id"] = parent_node["id"]
        all_relationships.append({
            "source_id": parent_node["id"],
            "target_id": section_root["id"],
            "type": "HAS_CHILD",
        })
        parsed_sections.append(section_root)
        all_nodes.extend(result["nodes"])
        all_relationships.extend(result["relationships"])
        unclassified_text.extend(result["unclassified_text"])

    all_references = [
        reference
        for section in document_data.get("sections", [])
        for reference in section.get("amendment_references", [])
    ]
    all_notes = document_data.get("amendment_notes", [])
    if not all_notes:
        all_notes = [
            note
            for section in document_data.get("sections", [])
            for note in section.get("amendment_notes", [])
        ]
    validation = validate_hierarchy(
        all_nodes,
        all_relationships,
        amendment_references=all_references,
        amendment_notes=all_notes,
        unclassified_text=unclassified_text,
    )
    amendment_validation = document_data.get("validation", {})
    existing_warning_messages = {
        warning.get("message")
        for warning in validation["warnings"]
    }
    for message in amendment_validation.get("warnings", []):
        if message not in existing_warning_messages:
            validation["warnings"].append({
                "code": "AMENDMENT_VALIDATION",
                "message": message,
            })
    return {
        "document_id": document_id,
        "sections": parsed_sections,
        "nodes": all_nodes,
        "relationships": all_relationships,
        "unclassified_text": unclassified_text,
        "validation": validation,
        "amendment_validation": amendment_validation,
    }
import json
from pathlib import Path


def process_json(input_path, output_path):

    with open(input_path, "r", encoding="utf-8") as file:
        document_data = json.load(file)

    result = parse_document_hierarchy(document_data)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(result, file, indent=4, ensure_ascii=False)

    print("Parsing completed.")
    print("Total nodes:", len(result["nodes"]))
    print("Total relationships:", len(result["relationships"]))
    print("Validation errors:", len(result["validation"]["errors"]))
    print("Validation warnings:", len(result["validation"]["warnings"]))


if __name__ == "__main__":

    import json
    from pathlib import Path

    # KIRANABOT project root
    BASE_DIR = Path(__file__).resolve().parents[3]

    INGESTION_DIR = BASE_DIR / "backend" / "ingestion"

    input_path = INGESTION_DIR / "document_inputs.json"
    output_path = INGESTION_DIR / "hierarchy_test.json"

    # Load the structure processor output
    with open(input_path, "r", encoding="utf-8") as file:
        extracted_data = json.load(file)

    # Locate the CGST Act
    cgst_document = next(
        document
        for document in extracted_data["documents"]
        if document["document_id"] == "2_CGST_ACT_FINAL"
    )

    # Initially test only Sections 16 and 17
    test_document = {
        **cgst_document,
        "sections": [
            section
            for section in cgst_document["sections"]
            if section["section_number"] in ("16", "17")
        ]
    }

    # Parse hierarchy
    result = parse_document_hierarchy(test_document)

    # Save output
    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(result, file, indent=4, ensure_ascii=False)

    print("\nHierarchy parsing completed.")
    print("Document:", test_document["document_title"])
    print("Sections processed:", len(test_document["sections"]))
    print("Total nodes:", len(result["nodes"]))
    print("Total relationships:", len(result["relationships"]))
    print("Validation errors:", len(result["validation"]["errors"]))
    print("Validation warnings:", len(result["validation"]["warnings"]))
    print("Output:", output_path)
