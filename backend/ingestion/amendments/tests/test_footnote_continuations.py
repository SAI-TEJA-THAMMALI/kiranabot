from pathlib import Path

from backend.ingestion.extractors.layout_extractor import parse_amendment_notes
from backend.ingestion.extractors.layout_extractor import inspect_pdf
from backend.ingestion.parsers.legal_parser import parse_legal_document


def test_single_page_note_and_two_notes_remain_separate():
    result = parse_amendment_notes([{
        "physical_page": 1,
        "amendment_notes": [
            "12 Inserted vide Finance Act, 2023.",
            "13 Omitted vide Notification No. 10/2024.",
        ],
    }])
    assert [note["reference"] for note in result["amendment_notes"]] == ["12", "13"]
    assert result["amendment_notes"][0]["source_pages"] == [1]


def test_supported_page_continuation_attaches_before_next_note():
    result = parse_amendment_notes([
        {
            "physical_page": 49,
            "amendment_notes": [
                "14 Substituted vide an Act, notified through Notification",
            ],
        },
        {
            "physical_page": 50,
            "main_content": ["No. 02/2019 - CT dated 29.01.2019."],
            "continuation_candidates": [{
                "text": "No. 02/2019 - CT dated 29.01.2019.",
                "source_page": 50,
                "block_index": 4,
                "bbox": [20, 350, 400, 370],
                "font_flags": [2],
            }],
            "amendment_notes": [
                "15 Omitted vide Finance Act, 2023.",
            ],
        },
    ])
    notes = result["amendment_notes"]
    assert [note["reference"] for note in notes] == ["14", "15"]
    assert "No. 02/2019" in notes[0]["text"]
    assert notes[0]["source_pages"] == [49, 50]
    assert notes[0]["source_blocks"][-1]["source_page"] == 50


def test_ambiguous_page_candidate_is_preserved_as_unclassified():
    result = parse_amendment_notes([
        {
            "physical_page": 1,
            "amendment_notes": ["12 Inserted under a relevant Act."],
        },
        {
            "physical_page": 2,
            "main_content": ["Some unrelated italic text."],
            "continuation_candidates": [{
                "text": "Some unrelated italic text.",
                "source_page": 2,
                "block_index": 6,
                "bbox": [20, 350, 400, 370],
                "font_flags": [2],
            }],
            "amendment_notes": ["13 Omitted vide Notification No. 10/2024."],
        },
    ])
    assert "Some unrelated italic text." not in result["amendment_notes"][0]["text"]
    assert result["unclassified_blocks"][0]["text"] == (
        "Some unrelated italic text."
    )


def test_actual_cgst_sections_16_17_preserve_note_14_continuation_and_dates():
    pdf_path = (
        Path(__file__).resolve().parents[4]
        / "data"
        / "GST Act(s) and Rule(s)-Bare Law.pdf"
    )
    regions = inspect_pdf(str(pdf_path), [47, 48, 49, 50])
    parsed = parse_legal_document(
        regions,
        document_id="CGST_ACT_2017",
        document_title="Central Goods and Services Tax Act, 2017",
    )
    sections = {
        section["section_number"]: section for section in parsed["sections"]
    }
    records = {
        record["reference"]: record for record in parsed["amendment_records"]
    }

    note_14 = records["14"]
    assert "No. 02/2019" in note_14["raw_text"]
    assert note_14["source_pages"] == [49, 50]
    assert note_14["effective_from"] == "2019-02-01"
    assert "No. 02/2019" not in "\n".join(
        line["text"]
        for line in sections["17"]["content"]
    )
    assert records["4"]["operation"] == "UNKNOWN"
    assert records["4"]["review_status"] == "PENDING"
    assert records["1"]["effective_from"] == "2022-01-01"
    assert sections["16"]["amendment_references"] == [
        str(number) for number in range(1, 12)
    ]
    assert sections["17"]["amendment_references"] == ["12", "13", "14", "15"]
    assert parsed["validation"]["unmatched_references"] == []
    assert parsed["validation"]["unreferenced_records"] == []
    assert parsed["validation"]["duplicate_associations"] == 0
