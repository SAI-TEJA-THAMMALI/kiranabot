from pathlib import Path
import fitz

from extractors.pdf_extractor import extract_pages

BASE_DIR = Path(__file__).resolve().parents[2]

pdf_path = (
    BASE_DIR
    / "data"
    / "GST Act(s) and Rule(s)-Bare Law.pdf"
)

output_path = (
    BASE_DIR
    / "backend"
    / "ingestion"
    / "extracted_act.txt"
)

with fitz.open(pdf_path) as document:
    total_pages = len(document)

pages = extract_pages(
    pdf_path,
    start_page=1,
    end_page=total_pages,
    output_format="text"
)

with open(output_path, "w", encoding="utf-8") as file:

    for page in pages:

        file.write(
            f"\n\n========== PHYSICAL PAGE "
            f"{page['physical_page']} ==========\n\n"
        )

        file.write(page["content"])

print("Extraction completed")
print("Total pages:", len(pages))
print("Output:", output_path)