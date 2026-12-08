
import re
import json
from pathlib import Path


SUBSECTION_PATTERN = re.compile(
    r"^\s*\((\d+)\)\s*(.*)"
)

CLAUSE_PATTERN = re.compile(
    r"^\s*\(([a-z]{1,2})\)\s*(.*)",
    re.IGNORECASE
)

ROMAN_PATTERN = re.compile(
    r"^\s*\((i{1,3}|iv|v|vi{0,3}|ix|x)\)\s*(.*)",
    re.IGNORECASE
)

EXPLANATION_PATTERN = re.compile(
    r"^\s*Explanation\s*\.?\s*[-–—]?\s*(.*)",
    re.IGNORECASE
)

PROVISO_PATTERN = re.compile(
    r"^\s*(Provided(?:\s+\w+)*\s+that)\s*(.*)",
    re.IGNORECASE
)


def clean_amendment_prefix(line):
    return re.sub(
        r"^\s*\d+\s*\[",
        "",
        line,
        count=1
    )


def parse_hierarchy(section_data):

    nodes = []
    counters = {}

    section_number = section_data["section_number"]
    root_id = f"CGST_S{section_number}"

    section_node = {
        "id": root_id,
        "parent_id": None,
        "type": "SECTION",
        "identifier": section_number,
        "text": "",
        "source_pages": []
    }

    nodes.append(section_node)

    current_subsection = None
    current_clause = None
    current_explanation = None
    current_node = None

    def next_id(node_type):
        counters[node_type] = counters.get(node_type, 0) + 1
        return counters[node_type]

    def add_node(node):
        nodes.append(node)
        return node

    def append_text(node, text, page):
        if node is None or not text.strip():
            return

        node["text"] += " " + text.strip()

        if page not in node["source_pages"]:
            node["source_pages"].append(page)

    def create_node(node_type, identifier, parent, text, page):

        node_id = (
            f"{parent['id']}_{node_type}_{next_id(node_type)}"
        )

        return {
            "id": node_id,
            "parent_id": parent["id"],
            "type": node_type,
            "identifier": identifier,
            "text": text.strip(),
            "source_pages": [page] if page else []
        }

    for item in section_data["content"]:

        original_line = item["text"].strip()
        page = item["source_page"]

        if not original_line:
            continue

        # Section heading
        if re.match(
            rf"^Section\s+{re.escape(section_number)}\.",
            original_line,
            re.IGNORECASE
        ):
            section_node["text"] = original_line

            if page not in section_node["source_pages"]:
                section_node["source_pages"].append(page)

            current_node = section_node
            continue

        line = clean_amendment_prefix(original_line)

        # 1. Subsection
        match = SUBSECTION_PATTERN.match(line)

        if match:
            identifier, text = match.groups()

            node = create_node(
                "SUBSECTION",
                f"({identifier})",
                section_node,
                text,
                page
            )

            add_node(node)

            current_subsection = node
            current_clause = None
            current_explanation = None
            current_node = node
            continue

        # Avoid processing nested elements without a subsection.
        if current_subsection is None:
            append_text(current_node, line, page)
            continue

        # 2. Explanation
        match = EXPLANATION_PATTERN.match(line)

        if match:
            parent = current_clause or current_subsection

            node = create_node(
                "EXPLANATION",
                "Explanation",
                parent,
                match.group(1),
                page
            )

            add_node(node)

            current_explanation = node
            current_node = node
            continue

        # 3. Proviso
        match = PROVISO_PATTERN.match(line)

        if match:
            node = create_node(
                "PROVISO",
                match.group(1),
                current_subsection,
                match.group(2),
                page
            )

            add_node(node)

            current_clause = None
            current_explanation = None
            current_node = node
            continue

        # 4. Roman numeral: classify using context
        match = ROMAN_PATTERN.match(line)

        if match:
            identifier, text = match.groups()
            identifier = identifier.lower()

            is_subclause = (
                current_explanation is not None
                or (
                    current_subsection["identifier"] == "(6)"
                    and identifier in {"i", "ii"}
                )
            )

            if is_subclause:

                parent = (
                    current_explanation
                    if current_explanation
                    else current_subsection
                )

                node = create_node(
                    "SUBCLAUSE",
                    f"({identifier})",
                    parent,
                    text,
                    page
                )

                add_node(node)
                current_node = node
                continue

        # 5. Alphabetical clause
        match = CLAUSE_PATTERN.match(line)

        if match:
            identifier, text = match.groups()

            node = create_node(
                "CLAUSE",
                f"({identifier})",
                current_subsection,
                text,
                page
            )

            add_node(node)

            current_clause = node
            current_explanation = None
            current_node = node
            continue

        # 6. Continuation text
        append_text(current_node, line, page)

    return {
        "section": section_node,
        "nodes": nodes
    }
def validate_hierarchy(result):

    nodes = result["nodes"]
    errors = []

    # 1. Check duplicate IDs
    ids = [node["id"] for node in nodes]

    if len(ids) != len(set(ids)):
        errors.append("Duplicate node IDs found.")

    # 2. Check missing parents
    id_set = set(ids)

    for node in nodes:
        parent_id = node["parent_id"]

        if parent_id is not None and parent_id not in id_set:
            errors.append(
                f"Missing parent {parent_id} for {node['id']}"
            )

    # 3. Check expected subsections
    expected = {f"({i})" for i in range(1, 7)}

    actual = {
        node["identifier"]
        for node in nodes
        if node["type"] == "SUBSECTION"
    }

    missing = expected - actual

    if missing:
        errors.append(
            f"Missing subsections: {sorted(missing)}"
        )

    # 4. Check expected Roman subclauses
    expected_subclauses = {"(i)", "(ii)"}

    actual_subclauses = {
        node["identifier"]
        for node in nodes
        if node["type"] == "SUBCLAUSE"
    }

    missing_subclauses = expected_subclauses - actual_subclauses

    if missing_subclauses:
        errors.append(
            f"Missing subclauses: {sorted(missing_subclauses)}"
        )

    return errors
def reconstruct_section(result):

    reconstructed = []

    for node in result["nodes"]:

        identifier = node.get("identifier", "")
        text = node.get("text", "")

        if node["type"] == "SECTION":
            reconstructed.append(
                f"Section {identifier}. {text}"
            )

        elif node["type"] == "EXPLANATION":
            reconstructed.append(
                f"Explanation. {text}"
            )

        else:
            reconstructed.append(
                f"{identifier} {text}"
            )

    return "\n".join(reconstructed)


if __name__ == "__main__":

    input_path = Path("section_16_combined.json")

    section_data = json.loads(
        input_path.read_text(encoding="utf-8")
    )
    

    result = parse_hierarchy(section_data)
    output_path = Path("section_16_hierarchy.json")
    print("\n========== NODE TEXT INSPECTION ==========")

    for node in result["nodes"]:
        print("\nID:", node["id"])
        print("TYPE:", node["type"])
        print("IDENTIFIER:", node["identifier"])
        print("TEXT:", repr(node["text"]))
        print("PARENT:", node["parent_id"])
        print("-" * 60)

    output_path.write_text(
        json.dumps(result, indent=4, ensure_ascii=False),
        encoding="utf-8"
    )

    print("Hierarchy parsing completed.")
    print("Total nodes:", len(result["nodes"]))

    for node in result["nodes"]:
        print(
            node["type"],
            node["identifier"],
            "Parent:",
            node["parent_id"]
        )
    errors = validate_hierarchy(result)

    if errors:
        print("\nValidation errors:")
        for error in errors:
            print("-", error)
    else:
        print("\nHierarchy validation passed.")
