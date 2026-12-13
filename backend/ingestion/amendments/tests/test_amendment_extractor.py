from backend.ingestion.amendments.amendment_extractor import (
    extract_amendment_records,
)


def extract_notes(notes, unclassified=None):
    return extract_amendment_records({
        "amendment_notes": notes,
        "unclassified_blocks": unclassified or [],
    }, "CGST_ACT_2017")


def test_simple_insertion():
    result = extract_notes([{
        "reference": "12",
        "text": "12 Inserted vide Finance Act, 2023",
        "source_pages": [47],
    }])
    record = result["records"][0]
    assert record["record_id"] == "CGST_ACT_2017_NOTE_12"
    assert record["operation"] == "INSERT"
    assert record["amending_document"] == "Finance Act, 2023"
    assert record["raw_text"] == "12 Inserted vide Finance Act, 2023"


def test_multi_line_note_preserves_pages():
    result = extract_notes([{
        "reference": "15",
        "text": "15 Substituted vide Finance Act, 2023, with effect from the notified date.",
        "source_pages": [47, 48],
    }])
    record = result["records"][0]
    assert record["operation"] == "SUBSTITUTE"
    assert record["source_pages"] == [47, 48]
    assert "2023" in record["normalized_text"]


def test_unknown_operation():
    record = extract_notes([{
        "reference": "16",
        "text": "16 Modified under the relevant provisions.",
        "source_pages": [48],
    }])["records"][0]
    assert record["operation"] == "UNKNOWN"
    assert record["warnings"]


def test_missing_document():
    record = extract_notes([{
        "reference": "17",
        "text": "17 Inserted.",
        "source_pages": [48],
    }])["records"][0]
    assert record["operation"] == "INSERT"
    assert record["amending_document"] is None
    assert any("document" in warning.lower() for warning in record["warnings"])


def test_duplicate_references_preserved_with_unique_ids():
    result = extract_notes([
        {"reference": "12", "text": "12 Inserted vide Finance Act, 2023.", "source_pages": [47]},
        {"reference": "12", "text": "12 Substituted vide Notification No. 10/2024.", "source_pages": [48]},
    ])
    assert len(result["records"]) == 2
    assert len({record["record_id"] for record in result["records"]}) == 2
    assert result["validation"]["duplicate_references"] == 1


def test_unclassified_block_preserved():
    result = extract_notes([], [{"text": "Some unexpected footnote text.", "source_page": 49}])
    assert result["records"] == []
    assert result["unclassified_blocks"][0]["text"] == "Some unexpected footnote text."


def test_arbitrary_length_reference():
    record = extract_notes([{
        "reference": "125",
        "text": "125 Inserted vide Finance Act, 2023.",
        "source_pages": [50],
    }])["records"][0]
    assert record["reference"] == "125"


def test_empty_description_and_missing_page_are_reported():
    result = extract_notes([{"reference": "19", "text": "19"}])
    record = result["records"][0]
    assert record["normalized_text"] == ""
    assert result["validation"]["unknown_operations"] == 1
    assert result["validation"]["unclassified"] == 1
    assert any("empty" in warning.lower() for warning in record["warnings"])
    assert any("source pages" in warning.lower() for warning in record["warnings"])


def test_extracts_only_explicit_effective_date():
    record = extract_notes([{
        "reference": "20",
        "text": "20 Inserted vide Finance Act, 2021, notified through "
                "Notification No. 39/2021 dated 21.12.2021, w.e.f. 01.01.2022.",
        "source_pages": [47],
    }])["records"][0]
    assert record["effective_from"] == "2022-01-01"
    assert record["effective_date_source_text"] == "w.e.f. 01.01.2022"


def test_notification_date_without_effective_date_is_not_inferred():
    record = extract_notes([{
        "reference": "21",
        "text": "21 Inserted vide Notification No. 39/2021 dated 21.12.2021.",
        "source_pages": [47],
    }])["records"][0]
    assert record["effective_from"] is None


def test_no_date_and_invalid_effective_date():
    no_date = extract_notes([{
        "reference": "22",
        "text": "22 Inserted vide Finance Act, 2023.",
        "source_pages": [47],
    }])["records"][0]
    invalid = extract_notes([{
        "reference": "23",
        "text": "23 Inserted vide Finance Act, w.e.f. 32.13.2023.",
        "source_pages": [47],
    }])["records"][0]
    assert no_date["effective_from"] is None
    assert invalid["effective_from"] is None
    assert invalid["effective_date_source_text"] == "w.e.f. 32.13.2023"
    assert any("malformed" in warning for warning in invalid["warnings"])


def test_textual_effective_date_and_multiple_effective_dates():
    textual = extract_notes([{
        "reference": "24",
        "text": "24 Inserted w.e.f. 1st January, 2022.",
        "source_pages": [47],
    }])["records"][0]
    ambiguous = extract_notes([{
        "reference": "25",
        "text": "25 Inserted w.e.f. 01.01.2022 and effective from 02.01.2022.",
        "source_pages": [47],
    }])["records"][0]
    assert textual["effective_from"] == "2022-01-01"
    assert ambiguous["effective_from"] is None
    assert any("Multiple explicit" in warning for warning in ambiguous["warnings"])


def test_with_effect_from_ordinal_date_with_line_break():
    record = extract_notes([{
        "reference": "26",
        "text": "26 Inserted with effect \nfrom 22nd June, 2017.",
        "source_pages": [47],
    }])["records"][0]
    assert record["effective_from"] == "2017-06-22"
    assert "22nd June, 2017" in record["effective_date_source_text"]


def test_note_four_style_ambiguity_stays_unknown_and_pending():
    record = extract_notes([{
        "reference": "4",
        "text": "4 Substituted vide an Act; this amendment was not notified and later omitted.",
        "source_pages": [47],
    }])["records"][0]
    assert record["operation"] == "UNKNOWN"
    assert record["review_status"] == "PENDING"
    assert "later omitted" in record["raw_text"]
    assert record["warnings"]


def test_multiple_operations_are_unknown_and_reviewed():
    record = extract_notes([{
        "reference": "18",
        "text": "18 Inserted and substituted vide ...",
        "source_pages": [51],
    }])["records"][0]
    assert record["operation"] == "UNKNOWN"
    assert any("Multiple possible operations" in warning for warning in record["warnings"])
