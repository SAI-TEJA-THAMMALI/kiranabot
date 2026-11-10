from pathlib import Path
from pdf_extractor import extract_pages

BASE_DIR = Path(__file__).resolve().parents[2]
print(BASE_DIR)

pdf_path = (
    BASE_DIR
    / "data"
    / "GST Act(s) and Rule(s)-Bare Law.pdf"
)

output_path = (
    BASE_DIR
    / "backend"
    / "ingestion"
    / "extracted_section_16.txt"
)

pages = extract_pages(
    pdf_path,
    start_page=47,
    end_page=54,
    output_format="text"
)

with open(output_path, "w", encoding="utf-8") as file:

    for page in pages:

        file.write(
            f"\n\n========== PHYSICAL PAGE "
            f"{page['physical_page']} ==========\n\n"
        )

        file.write(page["content"])

print(f"Extracted {len(pages)} pages")
print(f"Saved to: {output_path}")