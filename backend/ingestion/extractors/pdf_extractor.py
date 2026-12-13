import fitz
import hashlib
from pathlib import Path
from datetime import datetime, timezone


def calculate_file_hash(pdf_path):
    sha256 = hashlib.sha256()

    with open(pdf_path, "rb") as file:
        for block in iter(lambda: file.read(8192), b""):
            sha256.update(block)

    return sha256.hexdigest()


def extract_pdf(
    pdf_path,
    start_page=1,
    end_page=None,
    output_format="text",
    sort=True,
    get_text_options=None,
):
    pdf_path = Path(pdf_path)
    get_text_options = get_text_options or {}

    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)

    file_hash = calculate_file_hash(pdf_path)
    pages = []

    with fitz.open(pdf_path) as document:
        total_pages = len(document)

        if end_page is None:
            end_page = total_pages

        if start_page < 1 or end_page > total_pages:
            raise ValueError("Invalid PDF page range")

        if start_page > end_page:
            raise ValueError("Start page cannot exceed end page")

        for index in range(start_page - 1, end_page):
            page = document[index]

            try:
                content = page.get_text(output_format, sort=sort, **get_text_options)

                has_text = (
                    bool(content.strip()) if isinstance(content, str) else bool(content)
                )
                image_count = len(page.get_images(full=True))

                requires_ocr = not has_text and image_count > 0

                pages.append(
                    {
                        "physical_page": page.number + 1,
                        "content_type": output_format,
                        "content": content,
                        "extraction_status": ("SUCCESS" if has_text else "EMPTY"),
                        "image_count": image_count,
                        "requires_ocr": requires_ocr,
                    }
                )

            except Exception as error:
                pages.append(
                    {
                        "physical_page": page.number + 1,
                        "content_type": output_format,
                        "content": "",
                        "extraction_status": "FAILED",
                        "requires_ocr": True,
                        "error": str(error),
                    }
                )

        result = {
            "document_metadata": {
                "filename": pdf_path.name,
                "file_hash": file_hash,
                "total_pages": total_pages,
                "extracted_start_page": start_page,
                "extracted_end_page": end_page,
                "extraction_timestamp": datetime.now(timezone.utc).isoformat(),
                "extraction_method": "PyMuPDF",
            },
            "pages": pages,
        }

    return result


import json

result = extract_pdf(
    r"C:\Users\THAMMALI SAITEJA\OneDrive\Desktop\All Stuff\MyProjects\GROUP 1\KIRANABOT\data\GST Act(s) and Rule(s)-Bare Law.pdf"
)

with open("extracted_document.json", "w", encoding="utf-8") as file:
    json.dump(result, file, indent=4, ensure_ascii=False)
