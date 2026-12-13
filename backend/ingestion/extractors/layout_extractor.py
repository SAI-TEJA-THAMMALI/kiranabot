
import re
import fitz


AMENDMENT_START = re.compile(
    r"^\s*\d+\s+\S",
    re.IGNORECASE
)

SECTION_HEADING_PATTERN = re.compile(
    r"^\s*Section\s+(\d+[A-Za-z]?)\.\s*(.*)",
    re.IGNORECASE
)

AMENDMENT_MARKER_PATTERN = re.compile(
    r"(?<!\w)(\d+)\s*\["
)




RUNNING_HEADER_FOOTER = [
    re.compile(r"^Ch-V\s*:\s*Input Tax Credit$", re.I),
    re.compile(r"^Sec\s*16-21$", re.I),
    re.compile(r"^GST\s*&\s*Indirect Taxes Committee$", re.I),
    re.compile(r"^\d{1,3}$"),
]


AMENDMENT_NOTE_START = re.compile(
    r"^\s*(\d+)\s+"
    r"(?:\S.*)$",
    re.IGNORECASE,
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



def _note_block_entries(page_data):
    structured = page_data.get("amendment_note_blocks")
    if structured:
        return structured
    return [
        {
            "text": text,
            "source_page": page_data.get("physical_page"),
            "block_index": block_index,
        }
        for block_index, text in enumerate(page_data.get("amendment_notes", []))
    ]


def _last_note_context(page_regions):
    last_note = None
    for page_data in page_regions:
        page_number = page_data.get("physical_page")
        for block in _note_block_entries(page_data):
            block_text = str(block.get("text", ""))
            for line in block_text.splitlines():
                line = line.strip()
                if not line:
                    continue
                match = AMENDMENT_NOTE_START.match(line)
                if match:
                    last_note = {
                        "text": line,
                        "source_page": page_number,
                    }
                elif last_note is not None:
                    last_note["text"] += " " + line
                    last_note["source_page"] = page_number
    return last_note


def _is_confident_continuation(previous_text, next_text):
    tail = previous_text.rstrip().lower()
    head = next_text.lstrip()
    # Match only known split phrases so nearby italic text is not guessed into a note.
    expected_starts = (
        (r"\bnotification$", r"^no\.?\s*[\w/]"),
        (r"\bnotification\s+no\.?$", r"^[\w/]"),
        (r"\b(?:w\.?\s*e\.?\s*f\.?|dated)$", r"^\d"),
        (r"\b(?:section|sec\.?)$", r"^\d"),
    )
    return any(
        re.search(tail_pattern, tail) and re.search(head_pattern, head, re.I)
        for tail_pattern, head_pattern in expected_starts
    )


def resolve_footnote_continuations(page_regions):
    """Move layout-supported page-edge footnote continuations out of provision text."""
    resolved = []
    for page_data in page_regions:
        copied = dict(page_data)
        for key in (
            "main_content",
            "amendment_notes",
            "amendment_note_blocks",
            "continuation_candidates",
            "unclassified_amendment_blocks",
        ):
            if key in copied:
                copied[key] = [
                    dict(item) if isinstance(item, dict) else item
                    for item in (copied[key] or [])
                ]
        resolved.append(copied)

    for page_index, page_data in enumerate(resolved):
        candidates = page_data.get("continuation_candidates", [])
        if not candidates:
            continue

        candidate_text = "\n".join(
            str(block.get("text", "")) for block in candidates
        ).strip()
        previous_page = (
            resolved[page_index - 1] if page_index > 0 else None
        )
        previous_context = _last_note_context(resolved[:page_index])
        page_number = page_data.get("physical_page")
        previous_page_number = (
            previous_page.get("physical_page") if previous_page else None
        )
        can_attach = (
            previous_page is not None
            and previous_context is not None
            and isinstance(page_number, int)
            and isinstance(previous_page_number, int)
            and page_number == previous_page_number + 1
            and previous_context["source_page"] == previous_page_number
            and _is_confident_continuation(
                previous_context["text"],
                candidate_text,
            )
        )

        # These blocks initially look like provision text because this page's
        # first numbered footnote starts later; remove them before legal parsing.
        for block in candidates:
            text = str(block.get("text", ""))
            page_data["main_content"] = [
                main_block
                for main_block in page_data.get("main_content", [])
                if main_block != text
            ]

        if can_attach:
            # Keep the original page/block metadata while ordering it before this
            # page's next numbered footnote.
            if not previous_page.get("amendment_note_blocks"):
                previous_page["amendment_note_blocks"] = _note_block_entries(
                    previous_page
                )
            previous_page.setdefault("amendment_notes", []).extend(
                str(block.get("text", "")) for block in candidates
            )
            previous_page.setdefault("amendment_note_blocks", []).extend(
                {
                    **block,
                    "role": "continued_amendment_note",
                }
                for block in candidates
            )
        else:
            # An uncertain continuation remains visible for manual review.
            page_data.setdefault("unclassified_amendment_blocks", []).extend(
                {
                    **block,
                    "reason": (
                        "Italic footnote-like block at a page boundary could not "
                        "be confidently associated with an amendment note."
                    ),
                }
                for block in candidates
            )
        page_data["continuation_candidates"] = []

    return resolved


def _append_note_source_segment(note, segment):
    source_page = segment["source_page"]
    block_index = segment["block_index"]
    existing = next(
        (
            block for block in reversed(note["source_blocks"])
            if block["source_page"] == source_page
            and block["block_index"] == block_index
        ),
        None,
    )
    line = {
        "line_index": segment["line_index"],
        "text": segment["text"],
    }
    if existing is None:
        # Store each PDF block once and retain the specific lines used by the note.
        note["source_blocks"].append({
            "source_page": source_page,
            "block_index": block_index,
            "bbox": segment["bbox"],
            "block_text": segment["block_text"],
            "lines": [line],
        })
    else:
        existing["lines"].append(line)


def parse_amendment_notes(page_regions):
    resolved_regions = resolve_footnote_continuations(page_regions)
    notes = []
    unclassified_blocks = []

    for page_data in resolved_regions:
        page_number = page_data["physical_page"]
        for block in _note_block_entries(page_data):
            block_text = str(block.get("text", ""))
            for line_number, raw_line in enumerate(block_text.splitlines()):
                line = raw_line.strip()
                if not line:
                    continue

                source_block = {
                    "source_page": block.get("source_page", page_number),
                    "block_index": block.get("block_index"),
                    "line_index": line_number,
                    "bbox": block.get("bbox"),
                    "text": line,
                    "block_text": block.get("block_text", block_text),
                }
                match = AMENDMENT_NOTE_START.match(line)
                if match:
                    note = {
                        "reference": match.group(1),
                        "text": line,
                        "source_pages": [source_block["source_page"]],
                        "source_blocks": [],
                    }
                    _append_note_source_segment(note, source_block)
                    notes.append(note)
                elif notes:
                    notes[-1]["text"] += "\n" + line
                    if source_block["source_page"] not in notes[-1]["source_pages"]:
                        notes[-1]["source_pages"].append(source_block["source_page"])
                    _append_note_source_segment(notes[-1], source_block)
                else:
                    unclassified = {
                        "text": line,
                        "source_page": source_block["source_page"],
                    }
                    if block.get("bbox") is not None:
                        unclassified.update({
                            "block_index": block.get("block_index"),
                            "line_index": line_number,
                            "bbox": block.get("bbox"),
                            "block_text": block.get("block_text", block_text),
                            "reason": "Text does not begin with an amendment reference.",
                        })
                    unclassified_blocks.append(unclassified)

        unclassified_blocks.extend(
            page_data.get("unclassified_amendment_blocks", [])
        )

    return {
        "amendment_notes": notes,
        "unclassified_blocks": unclassified_blocks,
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

    text_blocks = []
    for block_index, block in enumerate(blocks):
        if "lines" not in block:
            continue
        text = get_block_text(block)
        if not text:
            continue
        spans = [
            span
            for line in block.get("lines", [])
            for span in line.get("spans", [])
            if span.get("text", "").strip()
        ]
        text_blocks.append({
            "text": text,
            "block_text": text,
            "block_index": block_index,
            "bbox": list(block["bbox"]),
            "font_sizes": [span.get("size") for span in spans],
            "font_flags": [span.get("flags") for span in spans],
            "is_italic": bool(spans) and all(
                span.get("flags", 0) & 2 for span in spans
            ),
        })

    # Find the first amendment footnote on this page.
    footnote_starts = [
        block["bbox"][1]
        for block in text_blocks
        if is_footnote_start(
            blocks[block["block_index"]]
        )
    ]

    footnote_start_y = (
        min(footnote_starts)
        if footnote_starts
        else None
    )

    main_blocks = []
    footnote_blocks = []
    main_block_metadata = []
    footnote_block_metadata = []

    for block in text_blocks:
        y_position = block["bbox"][1]
        text = block["text"]

        if footnote_start_y is not None and y_position >= footnote_start_y:
            footnote_blocks.append(text)
            footnote_block_metadata.append(block)
        else:
            main_blocks.append(text)
            main_block_metadata.append(block)

    ordered_main = sorted(main_block_metadata, key=lambda item: item["bbox"][1])
    if footnote_start_y is not None:
        candidate_pool = [
            block for block in ordered_main
            if block["bbox"][1] < footnote_start_y
        ]
    else:
        page_height = page.rect.height
        candidate_pool = [
            block for block in ordered_main
            if block["bbox"][1] >= page_height * 0.52
        ]

    continuation_candidates = []
    # Only a contiguous run of small italic blocks immediately before the
    # footnote boundary can be considered a page-edge continuation candidate.
    for block in reversed(candidate_pool):
        sizes = [size for size in block.get("font_sizes", []) if size is not None]
        is_small_italic = (
            block.get("is_italic")
            and sizes
            and max(sizes) <= 8.5
            and not AMENDMENT_NOTE_START.match(block["text"])
        )
        if not is_small_italic:
            if continuation_candidates:
                break
            continue
        continuation_candidates.append(block)
    continuation_candidates.reverse()

    def cleaned_metadata(block):
        cleaned = remove_page_furniture([block["text"]])
        if not cleaned:
            return None
        return {
            **block,
            "text": cleaned[0],
            "source_page": page.number + 1,
        }

    cleaned_note_blocks = [
        item for item in
        (cleaned_metadata(block) for block in footnote_block_metadata)
        if item is not None
    ]
    cleaned_candidates = [
        item for item in
        (cleaned_metadata(block) for block in continuation_candidates)
        if item is not None
    ]

    return {
        "physical_page": page.number + 1,
        "main_content": remove_page_furniture(main_blocks),
        "amendment_notes": remove_page_furniture(footnote_blocks),
        "amendment_note_blocks": cleaned_note_blocks,
        "continuation_candidates": cleaned_candidates,
        "unclassified_amendment_blocks": [],
        "footnote_start_y": footnote_start_y,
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


