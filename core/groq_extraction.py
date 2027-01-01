"""Groq chat completions with layout text or inline rendered PDF pages."""
from base64 import b64encode
from math import isfinite
from time import monotonic

import httpx
import pymupdf

from core.config import DEFAULT_GROQ_MODEL, Settings
from core.documents import extract_page_text, open_pdf
from core.extraction import ExtractionError, PROMPT, parse_invoice_response
from core.schemas import InvoiceExtract


GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
MAX_IMAGES = 3
MAX_IMAGE_SIDE = 2000
MAX_INLINE_BYTES = 4 * 1024 * 1024
MAX_TEXT_BYTES = 32 * 1024
JSON_CONTRACT = """
Return one JSON object with these keys:
invoice_number, invoice_date, vendor_name, vendor_tax_id, po_reference, currency,
net_amount, tax_amount, total_amount, line_items, extraction_warnings, evidence.
Use null for unavailable values. line_items is null or an array of objects with
description, quantity, unit_price and line_total. extraction_warnings is an array
of strings. evidence is an array of objects with field_name, source_page and
source_excerpt. Do not add keys outside this contract.
"""


def document_parts(contents: bytes) -> tuple[str, str | list[dict], int]:
    text = extract_page_text(contents)
    if text is not None:
        if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
            raise ExtractionError("Invoice text exceeds the Groq request limit.", category="document_limit")
        return "text", text, 0

    with open_pdf(contents) as document:
        if document.page_count > MAX_IMAGES:
            raise ExtractionError(
                f"Groq image extraction supports at most {MAX_IMAGES} PDF pages per request.",
                category="document_limit",
            )
        parts = []
        size = 0
        for number, page in enumerate(document, 1):
            longest = max(page.rect.width, page.rect.height)
            if not isfinite(longest) or longest <= 0:
                raise ExtractionError("A PDF page has invalid image dimensions.", category="document_limit")
            scale = min(2.5, MAX_IMAGE_SIDE / longest)
            pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            inline = b64encode(pixels.tobytes("jpeg", jpg_quality=90)).decode("ascii")
            size += len(inline)
            if size > MAX_INLINE_BYTES:
                raise ExtractionError("The rendered PDF exceeds the Groq image size limit.", category="document_limit")
            parts.extend([
                {"type": "text", "text": f"Source PDF page {number}"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{inline}"}},
            ])
        return "multimodal_images", parts, document.page_count


def groq_error(status: int) -> ExtractionError:
    if status in (401, 403):
        message = "Groq denied access. Check the API key and account access."
    elif status == 404:
        message = "The configured Groq model or endpoint is unavailable."
    elif status == 429:
        message = "Groq reached its request or token limit. Try again later."
    elif status == 400:
        message = "Groq rejected the extraction request. Check the configured model and document limits."
    else:
        message = f"Groq could not complete extraction (HTTP {status})."
    return ExtractionError(message, category=f"http_{status}")


class GroqExtractor:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.details: dict[str, str | bool | None] = {}

    async def extract_once(self, contents: bytes, *, timeout: float) -> InvoiceExtract:
        self.details = {"route": None, "actual_model": None, "request_sent": False}
        started = monotonic()
        if not self.settings.groq_api_key:
            raise ExtractionError(
                "Set GROQ_API_KEY in the environment or local Streamlit secrets.",
                category="configuration",
            )
        route, document, image_count = document_parts(contents)
        self.details["route"] = route
        request = {
            "model": self.settings.groq_model,
            "messages": [
                {"role": "system", "content": PROMPT + JSON_CONTRACT},
                {"role": "user", "content": document},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "max_completion_tokens": 1100 if image_count == 3 else 1800,
        }
        if self.settings.groq_model == DEFAULT_GROQ_MODEL:
            request["reasoning_effort"] = "none"

        remaining = timeout - (monotonic() - started)
        if remaining <= 0:
            raise ExtractionError("The Groq time budget expired while preparing the PDF.", category="timeout")
        try:
            async with httpx.AsyncClient(
                timeout=remaining, follow_redirects=False,
                headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
            ) as client:
                self.details["request_sent"] = True
                response = await client.post(GROQ_ENDPOINT, json=request)
        except httpx.TimeoutException:
            raise ExtractionError("Groq extraction timed out.", category="timeout") from None
        except httpx.TransportError:
            raise ExtractionError("Groq could not be reached.", category="connection") from None
        if response.status_code != 200:
            raise groq_error(response.status_code)
        try:
            payload = response.json()
            version = payload.get("model")
            self.details["actual_model"] = version if isinstance(version, str) else None
            choice = payload["choices"][0]
            content = choice["message"]["content"]
            if choice.get("finish_reason") == "length" or not isinstance(content, str):
                raise ValueError("Incomplete extraction response")
        except (AttributeError, ValueError, IndexError, KeyError, TypeError):
            raise ExtractionError("Groq returned an incomplete or invalid invoice response.") from None
        return parse_invoice_response(content, provider="Groq")
