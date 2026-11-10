import fitz
import hashlib
from pathlib import Path

def calculate_file_hash(pdf_path):
    sha256 = hashlib.sha256()

    with open(pdf_path,"rb") as file:
        for block in iter(lambda: file.read(8192),b""):
            sha256.update(block)
    return sha256.hexdigest()


"""
 In future we might encounter various pdfs or sections so we need to change the function such way that it could use diffrent arguments such as blocks,pages etc based on type of conetnt structure in pdf in page.get_text function
"""
def extract_pages(
    pdf_path,
    start_page=1,
    end_page=None,
    output_format="text",
    sort=True,
    get_text_options=None
):
    get_text_options = get_text_options or {}

    with fitz.open(pdf_path) as document:

        total_pages = len(document)

        if end_page is None:
            end_page = total_pages

        pages = []

        for index in range(start_page - 1, end_page):

            page = document[index]

            content = page.get_text(
                output_format,
                sort=sort,
                **get_text_options
            )

            pages.append({
                "physical_page": page.number + 1,
                "content_type": output_format,
                "content": content
            })

        # IMPORTANT: Outside the for loop
        return pages

if __name__ == "__main__":
    BASE_DIR = Path(__file__).resolve().parent.parent
    pdf_path =r"C:\Users\THAMMALI SAITEJA\OneDrive\Desktop\All Stuff\MyProjects\GROUP 1\KIRANABOT\data\GST Act(s) and Rule(s)-Bare Law.pdf"
    from collections import Counter

    pages = extract_pages(
        pdf_path,
        start_page=47,
        end_page=47,
        output_format="dict"
    )

    font_stats = Counter()

    for block in pages[0]["content"]["blocks"]:

        for line in block.get("lines", []):

            for span in line["spans"]:

                key = (
                    span["font"],
                    round(span["size"], 2),
                    span["flags"]
                )

                font_stats[key] += 1


    print("\nFONT DISTRIBUTION")

    for key, count in font_stats.most_common():
        print(f"{key} : {count}")

        print("SHA256:", calculate_file_hash(pdf_path))

    