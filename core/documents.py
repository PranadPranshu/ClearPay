from contextlib import contextmanager
from dataclasses import dataclass

import pymupdf


MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PAGES = 10
PREVIEW_MAX_PIXELS = 1200


class DocumentError(ValueError):
    """A PDF could not be opened or previewed."""


@dataclass(frozen=True)
class DocumentPreview:
    page_count: int
    first_page_has_text: bool
    first_page_png: bytes
    text_pages: int
    predominantly_scanned: bool


@dataclass(frozen=True)
class DocumentInspection:
    page_count: int
    text_pages: int
    predominantly_scanned: bool


@contextmanager
def open_pdf(contents: bytes):
    if len(contents) > MAX_FILE_BYTES:
        raise DocumentError("Choose a PDF that is 10 MB or smaller.")
    if b"%PDF-" not in contents[:1024]:
        raise DocumentError("Choose a valid PDF document.")

    try:
        with pymupdf.open(stream=contents, filetype="pdf") as document:
            if document.needs_pass:
                raise DocumentError("Remove the PDF password before uploading.")
            if not 1 <= document.page_count <= MAX_PAGES:
                raise DocumentError(f"Choose a PDF with between 1 and {MAX_PAGES} pages.")
            yield document
    except DocumentError:
        raise
    except (RuntimeError, ValueError) as error:
        raise DocumentError("The PDF is damaged or could not be read.") from error


def inspect_pdf(contents: bytes) -> DocumentInspection:
    with open_pdf(contents) as document:
        return inspect_pages(document)


def inspect_pages(document: pymupdf.Document) -> DocumentInspection:
    text_pages = 0
    image_only_pages = 0
    for page in document:
        text = page.get_text().strip()
        if text:
            text_pages += 1
        elif page.get_images() or page.get_image_info():
            image_only_pages += 1
    return DocumentInspection(
        page_count=document.page_count,
        text_pages=text_pages,
        predominantly_scanned=image_only_pages * 2 > document.page_count,
    )


def preview_pdf(contents: bytes) -> DocumentPreview:
    with open_pdf(contents) as document:
        first_page = document[0]
        longest_side = max(first_page.rect.width, first_page.rect.height)
        if longest_side <= 0:
            raise DocumentError("The first page has invalid dimensions.")
        scale = PREVIEW_MAX_PIXELS / longest_side
        image = first_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        inspection = inspect_pages(document)
        return DocumentPreview(
            page_count=document.page_count,
            first_page_has_text=bool(first_page.get_text().strip()),
            first_page_png=image.tobytes("png"),
            text_pages=inspection.text_pages,
            predominantly_scanned=inspection.predominantly_scanned,
        )


def extract_page_text(contents: bytes) -> str | None:
    """Use the PDF's layout-aware text only when every page has usable text."""
    pages = []
    with open_pdf(contents) as document:
        for index, page in enumerate(document, 1):
            text = page.get_text("text", sort=True).strip()
            if sum(character.isalnum() for character in text) < 40 or page.get_image_info():
                return None
            pages.append(f"--- PDF page {index} ---\n{text}")
    return "\n\n".join(pages)
