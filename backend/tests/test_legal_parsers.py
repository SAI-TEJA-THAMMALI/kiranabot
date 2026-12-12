import json
from pathlib import Path

from backend.ingestion.parsers.hierarchy_parser import (
    parse_document_hierarchy,
    parse_section_hierarchy,
    validate_hierarchy,
)
from backend.ingestion.parsers.legal_parser import (
    get_section,
    parse_legal_document,
)


ROOT = Path(__file__).resolve().parents[2]


def _section_data(content, **overrides):
    section = {
        "section_number": "16",
        "provision_type": "SECTION",
        "title": "Sample provision",
        "source_pages": [1],
        "content": content,
        "amendment_references": [],
        "amendment_notes": [],
    }
    section.update(overrides)
    return section


def test_legal_parser_recognizes_section_headings_and_ignores_references():
    parsed = parse_legal_document([
        {
            "physical_page": 1,
            "main_content": [
                "Preamble text.",
                "Section 16A. A sample heading.",
                "This applies under section 49 and Section 17.",
            ],
        }
    ], document_id="TEST")

    assert [section["section_number"] for section in parsed["sections"]] == ["16A"]
    assert parsed["sections"][0]["title"] == "A sample heading."
    assert parsed["sections"][0]["content"][1]["text"].startswith("This applies")
    assert parsed["unclassified_content"] == [
        {"text": "Preamble text.", "source_page": 1}
    ]
    assert get_section(parsed, "16A") is parsed["sections"][0]


def test_legal_parser_supports_multiple_sections_and_configurable_rule_headings():
    parsed = parse_legal_document([
        {
            "physical_page": 1,
            "main_content": [
                "Section 1. First.",
                "Content of the first.",
                "Section 2. Second.",
            ],
        }
    ])
    assert [section["section_number"] for section in parsed["sections"]] == ["1", "2"]

    rules = parse_legal_document(
        [{"physical_page": 3, "main_content": ["Rule 10A - A rule title", "(1) Text"]}],
        document_id="TEST_RULES",
        provision_type="RULE",
    )
    assert rules["sections"][0]["provision_type"] == "RULE"
    assert rules["sections"][0]["section_number"] == "10A"
    assert rules["sections"][0]["title"] == "A rule title"


def test_amendment_notes_are_extracted_and_associated_by_reference():
    parsed = parse_legal_document([
        {
            "physical_page": 47,
            "main_content": ["Section 16. Title.", "1[(a) amended text", "Other text"],
            "amendment_notes": [
                "Unclassified footnote",
                "1 Inserted by amendment.",
                "Continuation of note.",
            ],
        }
    ])

    provision = parsed["sections"][0]
    assert provision["amendment_references"] == ["1"]
    assert provision["amendment_notes"][0]["reference"] == "1"
    assert "Continuation of note." in provision["amendment_notes"][0]["text"]
    assert parsed["unclassified_amendment_blocks"] == [
        {"text": "Unclassified footnote", "source_page": 47}
    ]


def test_actual_extracted_section_16_classifies_roman_subclauses():
    with (ROOT / "section_16_combined.json").open(encoding="utf-8") as file:
        extracted = json.load(file)
    extracted["title"] = "Eligibility and conditions for taking input tax credit"
    extracted["provision_type"] = "SECTION"

    result = parse_section_hierarchy(extracted, "CGST_ACT_2017")
    roman_nodes = [
        node for node in result["nodes"]
        if node["identifier"] in ("i", "ii")
    ]

    explanations = {
        node["id"] for node in result["nodes"]
        if node["type"] == "EXPLANATION"
    }
    nested_roman_nodes = [
        node for node in roman_nodes if node["parent_id"] in explanations
    ]
    assert nested_roman_nodes
    assert all(node["type"] == "SUBCLAUSE" for node in nested_roman_nodes)


def test_context_builds_nested_hierarchy_and_preserves_page_continuations():
    section = _section_data([
        {"text": "Section 16. Sample provision.", "source_page": 1},
        {"text": "(1) Introductory text", "source_page": 1},
        {"text": "continues on the next page", "source_page": 2},
        {"text": "(a) Clause text", "source_page": 2},
        {"text": "Explanation. Clarifying text", "source_page": 3},
        {"text": "(i) Subclause text", "source_page": 3},
        {"text": "(ii) Another subclause", "source_page": 3},
        {"text": "(b) Another clause", "source_page": 3},
        {"text": "Provided that an exception applies", "source_page": 3},
    ], source_pages=[1, 2, 3])

    result = parse_section_hierarchy(section, "TEST")
    nodes = result["nodes"]
    subsection = next(node for node in nodes if node["type"] == "SUBSECTION")
    clause = next(node for node in nodes if node["type"] == "CLAUSE")
    subclause = next(node for node in nodes if node["type"] == "SUBCLAUSE")
    explanation = next(node for node in nodes if node["type"] == "EXPLANATION")
    proviso = next(node for node in nodes if node["type"] == "PROVISO")

    assert subsection["parent_id"] == result["section"]["id"]
    assert "continues on the next page" in subsection["text"]
    assert subsection["source_pages"] == [1, 2]
    assert clause["parent_id"] == subsection["id"]
    assert explanation["parent_id"] == clause["id"]
    assert subclause["parent_id"] == explanation["id"]
    assert proviso["parent_id"] == next(
        node["id"] for node in nodes
        if node["type"] == "CLAUSE" and node["identifier"] == "b"
    )
    assert result["validation"]["errors"] == []


def test_repeated_special_nodes_have_unique_deterministic_ids():
    section = _section_data([
        {"text": "(1) Text", "source_page": 1},
        {"text": "Provided that first.", "source_page": 1},
        {"text": "Provided that second.", "source_page": 1},
    ])

    first = parse_section_hierarchy(section, "TEST")
    second = parse_section_hierarchy(section, "TEST")
    provisos = [node for node in first["nodes"] if node["type"] == "PROVISO"]

    assert len({node["id"] for node in provisos}) == 2
    assert [node["id"] for node in first["nodes"]] == [
        node["id"] for node in second["nodes"]
    ]


def test_unrecognized_parenthetical_text_is_preserved_and_flagged():
    section = _section_data([
        {"text": "(1) Legal text", "source_page": 1},
        {"text": "(not-a-marker) retained text", "source_page": 1},
    ])

    result = parse_section_hierarchy(section, "TEST")
    subsection = next(node for node in result["nodes"] if node["type"] == "SUBSECTION")

    assert "(not-a-marker) retained text" in subsection["text"]
    assert result["validation"]["warnings"][0]["code"] == "UNCLASSIFIED_TEXT"


def test_validation_detects_duplicate_ids_and_missing_parents():
    duplicate = {
        "id": "duplicate",
        "parent_id": None,
        "type": "SECTION",
        "identifier": "1",
        "text": "Text",
        "source_pages": [1],
    }
    orphan = {
        "id": "orphan",
        "parent_id": "missing",
        "type": "CLAUSE",
        "identifier": "a",
        "text": "Text",
        "source_pages": [1],
    }
    validation = validate_hierarchy([duplicate, duplicate, orphan], [])
    codes = {error["code"] for error in validation["errors"]}

    assert "DUPLICATE_NODE_ID" in codes
    assert "MISSING_PARENT" in codes


def test_validation_rejects_invalid_parent_types_and_missing_edges():
    act = {
        "id": "act",
        "parent_id": None,
        "type": "ACT",
        "identifier": "ACT",
        "text": "Act title",
        "source_pages": [1],
    }
    subsection = {
        "id": "subsection",
        "parent_id": "act",
        "type": "SUBSECTION",
        "identifier": "1",
        "text": "Text",
        "source_pages": [1],
    }
    validation = validate_hierarchy([act, subsection], [])
    codes = {error["code"] for error in validation["errors"]}

    assert "INVALID_PARENT_TYPE" in codes
    assert "MISSING_PARENT_RELATIONSHIP" in codes


def test_document_hierarchy_reports_unresolved_amendment_references():
    section = _section_data(
        [{"text": "1[(a) Legal text", "source_page": 1}],
        amendment_references=["1"],
    )
    result = parse_document_hierarchy({
        "document_id": "TEST",
        "sections": [section],
        "amendment_notes": [],
    })

    assert result["validation"]["errors"] == []
    assert result["validation"]["warnings"][0]["code"] == (
        "UNRESOLVED_AMENDMENT_REFERENCE"
    )


def test_document_level_act_chapter_and_rule_subrule_nodes():
    act = parse_legal_document([
        {
            "physical_page": 1,
            "main_content": [
                "THE CENTRAL GOODS AND SERVICES TAX ACT, 2017",
                "CHAPTER V: Input Tax Credit",
                "Section 16. Sample section.",
                "(1) Section text",
            ],
        }
    ], document_id="CGST_ACT_2017")
    hierarchy = parse_document_hierarchy(act)

    chapter = next(node for node in hierarchy["nodes"] if node["type"] == "CHAPTER")
    section = next(node for node in hierarchy["nodes"] if node["type"] == "SECTION")
    assert chapter["identifier"] == "V"
    assert chapter["title"] == "Input Tax Credit"
    assert section["parent_id"] == chapter["id"]

    rule = _section_data(
        [
            {"text": "Rule 10. Sample rule.", "source_page": 1},
            {"text": "(1) Subrule text", "source_page": 1},
        ],
        provision_type="RULE",
        section_number="10",
        title="Sample rule",
    )
    rule_hierarchy = parse_section_hierarchy(rule, "CGST_RULES")
    assert any(node["type"] == "SUBRULE" for node in rule_hierarchy["nodes"])
