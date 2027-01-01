import csv
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pymupdf
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from core.config import DATA_DIR, SAMPLE_DIR


@dataclass(frozen=True)
class Supplier:
    vendor_id: str
    legal_name: str
    known_aliases: str
    tax_id: str
    address: str
    status: str = "ACTIVE"


ABC = Supplier(
    "V-001", "ABC Office Supplies", "ABC Office|ABC Office Supply Co.",
    "DEMO-TAX-ABC-001", "18 Papertrail Lane, Bengaluru, Karnataka",
)
XYZ = Supplier(
    "V-002", "XYZ Industrial Services", "XYZ Industrial|XYZ Services",
    "DEMO-TAX-XYZ-002", "46 Toolroom Avenue, Pune, Maharashtra",
)
METRO = Supplier(
    "V-003", "Metro Facilities Supply", "Metro Facilities",
    "", "7 Service Court, Hyderabad, Telangana",
)
ARCHIVE = Supplier(
    "V-004", "Archive Print House", "Archive Print",
    "DEMO-TAX-APH-004", "31 Typeset Road, Chennai, Tamil Nadu", "INACTIVE",
)


@dataclass(frozen=True)
class Invoice:
    filename: str
    supplier: Supplier
    number: str | None
    po: str | None
    items: tuple[tuple[str, int, int], ...]
    alternate_layout: bool = False
    scanned: bool = False
    supplier_bill: bool = False
    printed_total: Decimal | None = None


OFFICE_ITEMS = (("Executive desk organiser", 10, 1850), ("Recycled A4 paper carton", 10, 600))
INVOICES = (
    Invoice("A_happy_path.pdf", ABC, "INV-1001", "PO-1001", OFFICE_ITEMS),
    Invoice("B_duplicate_new_layout.pdf", ABC, "INV-1001", "PO-1001", OFFICE_ITEMS, True),
    Invoice("C1_partial_60000.pdf", ABC, "INV-2001", "PO-1002",
            (("Modular workstation assembly", 6, 10000),)),
    Invoice("C2_overbilling_50000.pdf", ABC, "INV-2002", "PO-1002",
            (("Modular workstation assembly", 5, 10000),)),
    Invoice("C3_partial_40000.pdf", ABC, "INV-2003", "PO-1002",
            (("Modular workstation assembly", 4, 10000),)),
    Invoice("D1_within_tolerance.pdf", ABC, "INV-3001", "PO-1003",
            (("Document and stationery kit", 100, 502),)),
    Invoice("D2_outside_tolerance.pdf", ABC, "INV-3002", "PO-1006",
            (("Document and stationery kit", 100, 525),)),
    Invoice("E_ambiguous_po.pdf", XYZ, "INV-4001", None,
            (("Preventive machine maintenance", 2, 15000),), True),
    Invoice("F_image_only_scan.pdf", METRO, "INV-5001", "PO-1007",
            (("Facility cleaning supply bundle", 5, 2400),), True, True),
    Invoice("G_alternative_vendor_format.pdf", METRO, "BILL-M702", "PO-1009",
            (("Filter cartridges", 4, 1250), ("Cleaning solvent", 5, 400),
             ("Protective mats", 3, 1000)), supplier_bill=True),
    Invoice("H_missing_invoice_number.pdf", ABC, None, "PO-1010",
            (("Storage folders", 10, 500),)),
    Invoice("I_incorrect_arithmetic.pdf", ABC, "INV-8001", "PO-1011",
            (("Archive boxes", 10, 1000),), printed_total=Decimal("12500")),
)


def write_csv(path: Path, headers, rows) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def write_procurement_data() -> None:
    write_csv(
        DATA_DIR / "vendors.csv",
        ("vendor_id", "legal_name", "known_aliases", "tax_registration_id", "status"),
        (
            (supplier.vendor_id, supplier.legal_name, supplier.known_aliases,
             supplier.tax_id, supplier.status)
            for supplier in (ABC, XYZ, METRO, ARCHIVE)
        ),
    )
    orders = (
        ("PO-1001", ABC, "Desk organisers and recycled paper", 24500, "false", "OPEN"),
        ("PO-1002", ABC, "Modular workstation assemblies", 100000, "true", "OPEN"),
        ("PO-1003", ABC, "Document and stationery kits", 50000, "false", "OPEN"),
        ("PO-1004", XYZ, "Quarterly preventive machine maintenance - Bay A", 30000, "false", "OPEN"),
        ("PO-1005", XYZ, "Quarterly preventive machine maintenance - Bay B", 30000, "false", "OPEN"),
        ("PO-1006", ABC, "Document and stationery kits", 50000, "false", "OPEN"),
        ("PO-1007", METRO, "Facility cleaning supplies", 12000, "false", "OPEN"),
        ("PO-1008", ARCHIVE, "Annual print stock", 18000, "false", "CLOSED"),
        ("PO-1009", METRO, "Facility maintenance materials", 10000, "false", "OPEN"),
        ("PO-1010", ABC, "Storage folders", 5000, "false", "OPEN"),
        ("PO-1011", ABC, "Archive boxes", 10000, "false", "OPEN"),
    )
    write_csv(
        DATA_DIR / "purchase_orders.csv",
        ("po_id", "vendor_id", "description", "currency", "authorised_net_amount", "issue_date",
         "status", "allow_partial_billing", "tolerance_percentage", "tolerance_absolute_cap"),
        (
            (po, supplier.vendor_id, description, "INR", amount, "2026-12-01",
             status, partial, "1.00", "500.00")
            for po, supplier, description, amount, partial, status in orders
        ),
    )


def render_invoice(invoice: Invoice) -> bytes:
    output = BytesIO()
    pdf = Canvas(output, pagesize=A4, invariant=True, pageCompression=1)
    width, height = A4
    pdf.setTitle(f"{invoice.supplier.legal_name} Invoice {invoice.number or ''}".rstrip())
    pdf.setAuthor(invoice.supplier.legal_name)
    ink = HexColor("#172437")
    muted = HexColor("#52647B")
    accent = HexColor("#374782" if invoice.alternate_layout else "#08645F")

    def text_at(x, y, text, *, size=10, bold=False, colour=ink, right=False):
        pdf.setFillColor(colour)
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        draw = pdf.drawRightString if right else pdf.drawString
        draw(x, height - y, text)

    def band(x, y, band_width, band_height, colour):
        pdf.setFillColor(colour)
        pdf.rect(x, height - y - band_height, band_width, band_height, fill=1, stroke=0)

    left, right = 48, width - 48
    if invoice.supplier_bill:
        band(0, 0, 18, height, accent)
        text_at(left, 68, "SUPPLY BILL", size=28, bold=True, colour=accent)
        text_at(right, 70, f"Bill No. {invoice.number}", size=14, bold=True, right=True)
        name_y, details_y = 116, 208
    elif invoice.alternate_layout:
        band(0, 0, width, 110, accent)
        text_at(left, 53, "TAX INVOICE", size=25, bold=True, colour=white)
        text_at(left, 80, invoice.number, size=14, colour=white)
        name_y, details_y = 152, 229
    else:
        band(left, 42, 42, 4, accent)
        text_at(right, 70, "TAX INVOICE", size=24, bold=True, right=True)
        if invoice.number:
            text_at(right, 93, f"Invoice no. {invoice.number}", size=12, right=True)
        name_y, details_y = 73, 173

    text_at(left, name_y, invoice.supplier.legal_name, size=15, bold=True)
    text_at(left, name_y + 20, invoice.supplier.address, colour=muted)
    if invoice.supplier.tax_id:
        text_at(left, name_y + 36, f"Tax registration: {invoice.supplier.tax_id}", colour=muted)

    text_at(left, details_y, "BILL TO", bold=True, colour=accent)
    text_at(left, details_y + 19, "Harbour Ridge Components Pvt. Ltd.")
    text_at(left, details_y + 35, "12 Assembly Park, Mumbai, Maharashtra", colour=muted)
    if invoice.alternate_layout:
        text_at(right, details_y, f"Invoice number: {invoice.number}", right=True)
    text_at(right, details_y + 19, "Invoice date: 2026-12-15", right=True)
    if invoice.po:
        label = "Order Ref." if invoice.supplier_bill else "Purchase order:"
        text_at(right, details_y + 35, f"{label} {invoice.po}", right=True)

    table_y = 457 if invoice.supplier_bill else details_y + 79
    band(left, table_y - 18, right - left, 28, accent)
    text_at(left + 12, table_y, "Description", bold=True, colour=white)
    text_at(right - 180, table_y, "Qty", bold=True, colour=white, right=True)
    text_at(right - 94, table_y, "Unit price", bold=True, colour=white, right=True)
    text_at(right - 12, table_y, "Line total", bold=True, colour=white, right=True)

    net = Decimal("0")
    row_y = table_y + 30
    for description, quantity, unit_price in invoice.items:
        line_total = Decimal(unit_price) * quantity
        net += line_total
        band(left, row_y - 15, right - left, 24, HexColor("#F1F4F8"))
        text_at(left + 12, row_y, description)
        text_at(right - 180, row_y, str(quantity), right=True)
        text_at(right - 94, row_y, f"{unit_price:,}.00", right=True)
        text_at(right - 12, row_y, f"{line_total:,.2f}", right=True)
        row_y += 28

    tax = (net * Decimal("0.18")).quantize(Decimal("0.01"))
    if invoice.supplier_bill:
        band(right - 255, 280, 255, 116, HexColor("#EAF2F5"))
    totals_y = 303 if invoice.supplier_bill else row_y + 28
    for offset, label, value in (
        (0, "Taxable Value" if invoice.supplier_bill else "Net amount", net),
        (24, "IGST (18%)" if invoice.supplier_bill else "Tax (18%)", tax),
        (54, "Amount Due" if invoice.supplier_bill else "Grand total",
         invoice.printed_total if invoice.printed_total is not None else net + tax),
    ):
        is_total = offset == 54
        if is_total:
            band(right - 238, totals_y + offset - 19, 238, 30, accent)
        colour = white if is_total else ink
        text_at(right - 226, totals_y + offset, label, bold=is_total, colour=colour)
        text_at(right - 12, totals_y + offset, f"INR {value:,.2f}",
                bold=is_total, colour=colour, right=True)

    text_at(left, height - 46, "Fictional invoice for ClearPay demonstration.", colour=muted)
    pdf.showPage()
    pdf.save()
    return output.getvalue()


def write_invoices() -> None:
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    for invoice in INVOICES:
        path = SAMPLE_DIR / invoice.filename
        contents = render_invoice(invoice)
        if invoice.scanned:
            with pymupdf.open(stream=contents, filetype="pdf") as source, pymupdf.open() as scan:
                page = source[0]
                pixels = page.get_pixmap(dpi=160, alpha=False)
                scan.new_page(width=page.rect.width, height=page.rect.height).insert_image(
                    page.rect, pixmap=pixels
                )
                scan.save(path, deflate=True, no_new_id=True)
        else:
            path.write_bytes(contents)


if __name__ == "__main__":
    write_invoices()
    write_procurement_data()
    print(f"Generated {len(INVOICES)} invoice PDFs and both procurement CSVs.")
