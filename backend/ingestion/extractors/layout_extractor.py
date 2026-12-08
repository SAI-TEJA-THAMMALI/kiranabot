
import re
import fitz


AMENDMENT_START = re.compile(
    r"^\s*\d+\s+"
    r"(Inserted|Substituted|Omitted|Amended|"
    r"Notified|Added|Deleted)\b",
    re.IGNORECASE
)

SECTION_HEADING_PATTERN = re.compile(
    r"^\s*Section\s+(\d+[A-Za-z]?)\.\s*(.*)",
    re.IGNORECASE
)

AMENDMENT_MARKER_PATTERN = re.compile(
    r"(?<!\w)(\d{1,2})\s*\["
)




RUNNING_HEADER_FOOTER = [
    re.compile(r"^Ch-V\s*:\s*Input Tax Credit$", re.I),
    re.compile(r"^Sec\s*16-21$", re.I),
    re.compile(r"^GST\s*&\s*Indirect Taxes Committee$", re.I),
    re.compile(r"^\d{1,3}$"),
]


AMENDMENT_NOTE_START = re.compile(
    r"^\s*(\d+)\s+"
    r"(Inserted|Substituted|Omitted|Amended|"
    r"Notified|Added|Deleted)\b",
    re.IGNORECASE
)


def extract_section_data(
    page_regions,
    amendment_result,
    target_section
):
    """
    Extract one legal section across multiple PDF pages.

    Returns:
        Main legal content belonging to the section.
        Amendment notes referenced by that section.
    """

    section_found = False
    section_completed = False

    section_content = []
    amendment_references = set()
    source_pages = []

    for page_data in page_regions:

        page_number = page_data["physical_page"]

        for block in page_data["main_content"]:

            for line in block.splitlines():

                line = line.strip()

                if not line:
                    continue

                heading_match = SECTION_HEADING_PATTERN.match(line)

                # Detect section boundaries.
                if heading_match:

                    section_number = heading_match.group(1)

                    if section_found:
                        if section_number != str(target_section):
                            section_completed = True
                            break

                    if section_number == str(target_section):
                        section_found = True

                    else:
                        continue

                if section_completed:
                    break

                if not section_found:
                    continue

                # Store the legal text.
                section_content.append({
                    "text": line,
                    "source_page": page_number
                })

                if page_number not in source_pages:
                    source_pages.append(page_number)

                # Find amendment markers in this legal text.
                markers = AMENDMENT_MARKER_PATTERN.findall(line)

                amendment_references.update(markers)

            if section_completed:
                break

        if section_completed:
            break

    if not section_found:
        raise ValueError(
            f"Section {target_section} was not found."
        )

    # Associate only referenced amendment notes.
    selected_notes = [
        note
        for note in amendment_result["amendment_notes"]
        if note["reference"] in amendment_references
    ]

    return {
        "section_number": str(target_section),
        "source_pages": source_pages,
        "content": section_content,
        "amendment_references": sorted(
            amendment_references,
            key=int
        ),
        "amendment_notes": selected_notes
    }



def parse_amendment_notes(page_regions):
    notes = []
    unclassified_blocks = []

    for page_data in page_regions:
        page_number = page_data["physical_page"]

        for block in page_data["amendment_notes"]:
            for line in block.splitlines():
                line = line.strip()

                if not line:
                    continue

                match = AMENDMENT_NOTE_START.match(line)

                if match:
                    # Start a new amendment record.
                    notes.append({
                        "reference": match.group(1),
                        "text": line,
                        "source_pages": [page_number]
                    })

                elif notes:
                    # Continuation of the previous amendment note.
                    notes[-1]["text"] += " " + line

                    if page_number not in notes[-1]["source_pages"]:
                        notes[-1]["source_pages"].append(page_number)

                else:
                    # Preserve unexpected text rather than discarding it.
                    unclassified_blocks.append({
                        "text": line,
                        "source_page": page_number
                    })

    return {
        "amendment_notes": notes,
        "unclassified_blocks": unclassified_blocks
    }



def remove_page_furniture(blocks):
    cleaned_blocks = []

    for block in blocks:
        lines = block.splitlines()
        retained_lines = []

        for line in lines:
            line = line.strip()

            if not line:
                continue

            is_page_furniture = any(
                pattern.match(line)
                for pattern in RUNNING_HEADER_FOOTER
            )

            if not is_page_furniture:
                retained_lines.append(line)

        if retained_lines:
            cleaned_blocks.append("\n".join(retained_lines))

    return cleaned_blocks


def get_block_text(block):
    """Combine text spans in a PDF block."""
    return "\n".join(
        "".join(span["text"] for span in line["spans"])
        for line in block.get("lines", [])
    ).strip()


def is_footnote_start(block):
    """Identify the beginning of an amendment footnote."""

    text = get_block_text(block)

    if not AMENDMENT_START.match(text):
        return False

    spans = [
        span
        for line in block.get("lines", [])
        for span in line["spans"]
        if span["text"].strip()
    ]

    if not spans:
        return False

    # Footnotes in this PDF use small italic text.
    return all(
        span["flags"] & 2
        for span in spans
    )


def extract_page_regions(page):
    """
    Separate main legal text and amendment footnotes
    using PDF block positions and formatting.
    """

    blocks = page.get_text("dict")["blocks"]

    text_blocks = [
        block for block in blocks
        if "lines" in block and get_block_text(block)
    ]

    # Find the first amendment footnote on this page.
    footnote_starts = [
        block["bbox"][1]
        for block in text_blocks
        if is_footnote_start(block)
    ]

    footnote_start_y = (
        min(footnote_starts)
        if footnote_starts
        else None
    )

    main_blocks = []
    footnote_blocks = []

    for block in text_blocks:
        y_position = block["bbox"][1]
        text = get_block_text(block)

        if footnote_start_y is not None and y_position >= footnote_start_y:
            footnote_blocks.append(text)
        else:
            main_blocks.append(text)

    return {
    "physical_page": page.number + 1,
    "main_content": remove_page_furniture(main_blocks),
    "amendment_notes": remove_page_furniture(footnote_blocks),
    "footnote_start_y": footnote_start_y
}


def inspect_pdf(pdf_path, page_numbers):
    results = []

    with fitz.open(pdf_path) as document:
        for page_number in page_numbers:
            page = document[page_number - 1]

            results.append(
                extract_page_regions(page)
            )

    return results



# if __name__ == "__main__":

#     pdf_path = (
#            r"C:\Users\THAMMALI SAITEJA\OneDrive\Desktop"
#            r"\All Stuff\MyProjects\GROUP 1\KIRANABOT"
#            r"\data\GST Act(s) and Rule(s)-Bare Law.pdf"
#        )

#     page_regions = inspect_pdf(pdf_path, [47, 48, 49])

#     amendment_result = parse_amendment_notes(page_regions)

#     for note in amendment_result["amendment_notes"]:
#         print("\nReference:", note["reference"])
#         print("Pages:", note["source_pages"])
#         print("Text:", note["text"])

#     print(
#         "\nUnclassified blocks:",
#         amendment_result["unclassified_blocks"]
#     )

if __name__ == "__main__":

    pdf_path = (
           r"C:\Users\THAMMALI SAITEJA\OneDrive\Desktop"
           r"\All Stuff\MyProjects\GROUP 1\KIRANABOT"
           r"\data\GST Act(s) and Rule(s)-Bare Law.pdf"
       )

    # Extract the three pages.
    page_regions = inspect_pdf(
        pdf_path,
        [47, 48, 49]
    )

    # Parse amendment notes.
    amendment_result = parse_amendment_notes(
        page_regions
    )

    # Extract Section 16.
    section_data = extract_section_data(
        page_regions,
        amendment_result,
        target_section=16
    )

    print("Section:", section_data["section_number"])
    print("Pages:", section_data["source_pages"])

    print(
        "Amendment references:",
        section_data["amendment_references"]
    )

    print(
        "Total legal lines:",
        len(section_data["content"])
    )

    print(
        "Total amendment notes:",
        len(section_data["amendment_notes"])
    )

    # Save output.
    import json
    from pathlib import Path

    output_path = Path("section_16_combined.json")

    output_path.write_text(
        json.dumps(
            section_data,
            indent=4,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    print("Saved:", output_path.resolve())


