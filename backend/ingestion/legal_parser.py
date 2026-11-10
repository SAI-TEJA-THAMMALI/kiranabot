
import re
import json
from pathlib import Path


# --------------------------------------------------
# REGEX PATTERNS
# --------------------------------------------------

SECTION_PATTERN = re.compile(
    r"^\s*Section\s+(\d+)\.\s*(.*)",
    re.IGNORECASE
)

SUBSECTION_PATTERN = re.compile(
    r"^\s*\((\d+)\)\s*(.*)"
)

CLAUSE_PATTERN = re.compile(
    r"^\s*\(([a-z]{1,2})\)\s*(.*)"
)

SUBCLAUSE_PATTERN = re.compile(
    r"^\s*\(([ivxlcdm]+)\)\s*(.*)",
    re.IGNORECASE
)

EXPLANATION_PATTERN = re.compile(
    r"^\s*Explanation\s*\.?\s*[-–—]?\s*(.*)",
    re.IGNORECASE
)

PROVISO_PATTERN = re.compile(
    r"^\s*(Provided(?:\s+\w+)?\s+that)\s*(.*)",
    re.IGNORECASE
)

AMENDMENT_NOTE_PATTERN = re.compile(
    r"^\s*\d+\s+"
    r"(Inserted|Substituted|Omitted|Amended|"
    r"Notified|Added|Deleted)\b",
    re.IGNORECASE
)

PAGE_PATTERN = re.compile(
    r"^========== PHYSICAL PAGE (\d+) ==========$"
)


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def remove_amendment_prefix(line):
    """
    Remove a leading amendment reference for
    structural classification.

    Example:
        1[(aa) some text
        becomes:
        (aa) some text

    Original text is preserved separately.
    """

    return re.sub(
        r"^\s*\d+\s*\[",
        "",
        line
    )


def create_node(
    node_id,
    parent_id,
    node_type,
    identifier,
    text,
    page
):
    return {
        "id": node_id,
        "parent_id": parent_id,
        "type": node_type,
        "identifier": identifier,
        "text": text.strip(),
        "source_pages": [page] if page else []
    }


# --------------------------------------------------
# SECTION 16 PARSER
# --------------------------------------------------

def parse_section_16(raw_text):

    nodes = []
    amendment_notes = []

    section = None

    current_subsection = None
    current_clause = None
    current_explanation = None
    current_node = None

    current_page = None
    inside_section = False
    inside_amendment_note = False

    counters = {}

    def next_id(node_type):
        counters[node_type] = counters.get(node_type, 0) + 1
        return counters[node_type]

    def add_node(node):
        nodes.append(node)
        return node

    def append_text(node, text, page):
        if not node or not text.strip():
            return

        node["text"] += " " + text.strip()

        if page and page not in node["source_pages"]:
            node["source_pages"].append(page)

    # --------------------------------------------------
    # PROCESS EACH LINE
    # --------------------------------------------------

    for original_line in raw_text.splitlines():

        line = original_line.strip()

        if not line:
            continue

        # Track physical PDF page
        page_match = PAGE_PATTERN.match(line)

        if page_match:
            current_page = int(page_match.group(1))
            continue

        # Find Section 16
        if not inside_section:

            match = SECTION_PATTERN.match(line)

            if match and match.group(1) == "16":

                inside_section = True

                section = create_node(
                    "CGST_S16",
                    None,
                    "SECTION",
                    "16",
                    match.group(2),
                    current_page
                )

                add_node(section)
                current_node = section

            continue

        # Stop when Section 17 begins
        next_section = SECTION_PATTERN.match(line)

        if next_section and next_section.group(1) != "16":
            break

        # Ignore running headers and page footers
        if line.startswith("Ch-V :"):
            continue

        if line.startswith("GST & Indirect Taxes Committee"):
            continue

        # Detect amendment footnotes
        if AMENDMENT_NOTE_PATTERN.match(line):

            inside_amendment_note = True

            amendment_notes.append({
                "reference": re.match(
                    r"^\s*(\d+)",
                    line
                ).group(1),
                "text": line,
                "source_page": current_page
            })

            current_node = None
            continue

        # Continuation of amendment footnote
        if inside_amendment_note:

            amendment_notes[-1]["text"] += " " + line
            continue

        # Remove amendment prefix for classification.
        # Keep original line available for text preservation.
        clean_line = remove_amendment_prefix(line)

        # --------------------------------------------------
        # SUBSECTION
        # --------------------------------------------------

        match = SUBSECTION_PATTERN.match(clean_line)

        if match:

            identifier = match.group(1)

            node = create_node(
                f"CGST_S16_{identifier}",
                "CGST_S16",
                "SUBSECTION",
                f"({identifier})",
                match.group(2),
                current_page
            )

            add_node(node)

            current_subsection = node
            current_clause = None
            current_explanation = None
            current_node = node

            continue

        # --------------------------------------------------
        # EXPLANATION
        # --------------------------------------------------

        match = EXPLANATION_PATTERN.match(clean_line)

        if match:

            parent = (
                current_clause
                if current_clause
                else current_subsection
            )

            if parent is None:
                parent = section

            node_id = (
                f"{parent['id']}_EXPL_{next_id('EXPL')}"
            )

            node = create_node(
                node_id,
                parent["id"],
                "EXPLANATION",
                "Explanation",
                match.group(1),
                current_page
            )

            add_node(node)

            current_explanation = node
            current_node = node

            continue

        # --------------------------------------------------
        # PROVISO
        # --------------------------------------------------

        match = PROVISO_PATTERN.match(clean_line)

        if match:

            parent = (
                current_clause
                if current_clause
                else current_subsection
            )

            if parent is None:
                parent = section

            node = create_node(
                f"{parent['id']}_PROVISO_{next_id('PROVISO')}",
                parent["id"],
                "PROVISO",
                match.group(1),
                match.group(2),
                current_page
            )

            add_node(node)

            current_node = node
            current_explanation = None

            continue

        # --------------------------------------------------
        # SUBCLAUSE
        # --------------------------------------------------

        if current_explanation:

            match = SUBCLAUSE_PATTERN.match(clean_line)

            if match:

                identifier = match.group(1)

                node = create_node(
                    f"{current_explanation['id']}_{identifier}",
                    current_explanation["id"],
                    "SUBCLAUSE",
                    f"({identifier})",
                    match.group(2),
                    current_page
                )

                add_node(node)
                current_node = node

                continue

        # --------------------------------------------------
        # CLAUSE
        # --------------------------------------------------

        match = CLAUSE_PATTERN.match(clean_line)

        if match and current_subsection:

            identifier = match.group(1)

            node = create_node(
                f"{current_subsection['id']}_{identifier.upper()}",
                current_subsection["id"],
                "CLAUSE",
                f"({identifier})",
                match.group(2),
                current_page
            )

            add_node(node)

            current_clause = node
            current_explanation = None
            current_node = node

            continue

        # --------------------------------------------------
        # CONTINUATION TEXT
        # --------------------------------------------------

        if current_node:
            append_text(current_node, line, current_page)

    return {
        "section": section,
        "nodes": nodes,
        "amendment_notes": amendment_notes
    }


# --------------------------------------------------
# EXECUTION
# --------------------------------------------------

if __name__ == "__main__":

    BASE_DIR = Path(__file__).resolve().parents[2]

    input_path = (
        BASE_DIR
        / "backend"
        / "ingestion"
        / "extracted_section_16.txt"
    )

    output_path = (
        BASE_DIR
        / "backend"
        / "ingestion"
        / "section_16.json"
    )

    raw_text = input_path.read_text(encoding="utf-8")

    result = parse_section_16(raw_text)

    output_path.write_text(
        json.dumps(result, indent=4, ensure_ascii=False),
        encoding="utf-8"
    )

    print("Parsing completed.")
    print("Total legal nodes:", len(result["nodes"]))
    print(
        "Amendment notes:",
        len(result["amendment_notes"])
    )
    print("Output:", output_path)
