
import fitz
import json
from pathlib import Path


def extract_toc(pdf_path):

    with fitz.open(pdf_path) as doc:

        toc = doc.get_toc()

        entries = []

        for level, title, page_number in toc:

            entries.append({
                "level": level,
                "title": title.strip(),
                "physical_page": page_number
            })

        return {
            "total_pages": len(doc),
            "toc_entries": entries
        }


if __name__ == "__main__":

    BASE_DIR = Path(__file__).resolve().parents[3]

    PDF_PATH = BASE_DIR / "data" / "GST Act(s) and Rule(s)-Bare Law.pdf"

    OUTPUT_PATH = BASE_DIR / "data" / "document_toc.json"

    result = extract_toc(PDF_PATH)

    with open(OUTPUT_PATH, "w", encoding="utf-8") as file:
        json.dump(result, file, indent=4, ensure_ascii=False)

    print("TOC extraction completed.")
    print("Total entries:", len(result["toc_entries"]))
