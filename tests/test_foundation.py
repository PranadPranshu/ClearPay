from datetime import UTC
from decimal import Decimal
from uuid import uuid4

import pymupdf
import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from streamlit.testing.v1 import AppTest

from core.config import ROOT, SAMPLE_DIR
from core.documents import MAX_FILE_BYTES, MAX_PAGES, DocumentError, preview_pdf
from core.models import ApprovedInvoice, WorkflowRun
from core.repository import Repository
from core.schemas import Decision, ExecutionStatus, InvoiceExtract, PurchaseOrderStatus


def test_extraction_schema_preserves_nulls_and_decimal_precision():
    invoice = InvoiceExtract.model_validate_json('{"net_amount":"24500.01","po_reference":null}')

    assert invoice.net_amount == Decimal("24500.01")
    assert invoice.invoice_number is None
    assert invoice.po_reference is None
    assert invoice.tax_amount is None
    assert invoice.model_dump(mode="json")["net_amount"] == "24500.01"
    with pytest.raises(ValidationError):
        InvoiceExtract(net_amount="not an amount")
    with pytest.raises(ValidationError):
        InvoiceExtract.model_validate({"decision": "APPROVED"})


@pytest.mark.parametrize(
    ("filename", "invoice_no", "po_id", "net"),
    [
        ("A_happy_path.pdf", "INV-1001", "PO-1001", "24,500.00"),
        ("B_duplicate_new_layout.pdf", "INV-1001", "PO-1001", "24,500.00"),
        ("C1_partial_60000.pdf", "INV-2001", "PO-1002", "60,000.00"),
        ("C2_overbilling_50000.pdf", "INV-2002", "PO-1002", "50,000.00"),
        ("C3_partial_40000.pdf", "INV-2003", "PO-1002", "40,000.00"),
        ("D1_within_tolerance.pdf", "INV-3001", "PO-1003", "50,200.00"),
        ("D2_outside_tolerance.pdf", "INV-3002", "PO-1006", "52,500.00"),
        ("E_ambiguous_po.pdf", "INV-4001", None, "30,000.00"),
    ],
)
def test_text_invoice_fixtures(filename, invoice_no, po_id, net):
    with pymupdf.open(SAMPLE_DIR / filename) as document:
        assert document.page_count == 1
        contents = document[0].get_text()

    assert invoice_no in contents
    assert f"Net amount\nINR {net}" in contents
    if po_id:
        assert f"Purchase order: {po_id}" in contents
    else:
        assert "Purchase order:" not in contents

    if invoice_no == "INV-1001":
        assert "ABC Office Supplies" in contents
        assert "Tax (18%)\nINR 4,410.00" in contents
        assert "Grand total\nINR 28,910.00" in contents


def test_duplicate_pdf_differs_and_scan_contains_only_an_image():
    original = (SAMPLE_DIR / "A_happy_path.pdf").read_bytes()
    duplicate = (SAMPLE_DIR / "B_duplicate_new_layout.pdf").read_bytes()
    scan = SAMPLE_DIR / "F_image_only_scan.pdf"
    assert original != duplicate
    assert preview_pdf(original).first_page_png != preview_pdf(duplicate).first_page_png
    with pymupdf.open(scan) as document:
        assert document.page_count == 1
        assert len(document[0].get_images()) == 1
        assert not document[0].get_text().strip()

    preview = preview_pdf(scan.read_bytes())
    assert preview.page_count == 1
    assert not preview.first_page_has_text
    assert preview.first_page_png.startswith(b"\x89PNG")


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        (b"Plain text", "valid PDF"),
        (b"%PDF-1.7\nThis is not a functioning document.", "damaged"),
        (b"%PDF-1.7" + b" " * MAX_FILE_BYTES, "10 MB"),
    ],
)
def test_preview_rejects_invalid_file(contents, message):
    with pytest.raises(DocumentError, match=message):
        preview_pdf(contents)


def test_preview_rejects_password_and_page_limit():
    with pymupdf.open() as document:
        document.new_page()
        locked = document.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner",
            user_pw="preview-test",
        )
        for _ in range(MAX_PAGES):
            document.new_page()
        too_many_pages = document.tobytes()

    with pytest.raises(DocumentError, match="password"):
        preview_pdf(locked)
    with pytest.raises(DocumentError, match="between 1 and 10 pages"):
        preview_pdf(too_many_pages)


def test_seeded_procurement_and_run_history_survive_reopening(tmp_path):
    url = f"sqlite:///{tmp_path / 'history.db'}"
    repository = Repository(url)
    repository.initialize()
    first = repository.create_workspace()
    second = repository.create_workspace()
    assert first != second
    assert repository.list_runs(first) == []
    assert len(repository.list_vendors(first)) == 4
    orders = {order.po_id: order for order in repository.list_purchase_orders(first)}
    assert len(orders) == 11
    assert orders["PO-1001"].authorised_net_amount == Decimal("24500.00")
    assert orders["PO-1002"].allow_partial_billing
    assert orders["PO-1008"].status == PurchaseOrderStatus.CLOSED

    run_id = str(uuid4())
    with repository.sessions.begin() as session:
        session.add(WorkflowRun(
            workspace_id=first,
            run_id=run_id,
            input_filename="incomplete.pdf",
            execution_status=ExecutionStatus.COMPLETED,
            extracted_invoice={"invoice_number": None, "net_amount": "24500.01"},
            final_decision=Decision.MANUAL_REVIEW,
        ))
        persisted_minor_units = session.execute(
            text(
                "SELECT authorised_net_amount FROM purchase_orders "
                "WHERE workspace_id = :workspace AND po_id = 'PO-1001'"
            ),
            {"workspace": first},
        ).scalar_one()
        assert persisted_minor_units == 2_450_000
    repository.engine.dispose()

    reopened = Repository(url)
    try:
        run, = reopened.list_runs(first)
        assert run.run_id == run_id
        assert run.created_at.tzinfo is UTC
        assert run.extracted_invoice["net_amount"] == "24500.01"
        assert run.final_decision == Decision.MANUAL_REVIEW
        assert reopened.list_runs(second) == []
    finally:
        reopened.engine.dispose()


def test_ledger_enforces_workspaces_and_vendor_invoice_uniqueness(tmp_path):
    repository = Repository(f"sqlite:///{tmp_path / 'ledger.db'}")
    repository.initialize()
    first = repository.create_workspace()
    second = repository.create_workspace()

    def insert_ledger(workspace_id: str, po_id: str, invoice_number: str = "INV-1001") -> None:
        run_id = str(uuid4())
        with repository.sessions.begin() as session:
            session.add(WorkflowRun(
                workspace_id=workspace_id,
                run_id=run_id,
                input_filename="fixture.pdf",
                execution_status=ExecutionStatus.COMPLETED,
                final_decision=Decision.APPROVED,
            ))
            session.flush()
            session.add(ApprovedInvoice(
                workspace_id=workspace_id,
                run_id=run_id,
                vendor_id="V-001",
                normalised_invoice_number=invoice_number,
                po_id=po_id,
                net_amount=Decimal("24500.00"),
                tax_amount=Decimal("4410.00"),
                total_amount=Decimal("28910.00"),
                currency="INR",
            ))

    try:
        insert_ledger(first, "PO-1001")
        with pytest.raises(IntegrityError, match="UNIQUE constraint failed"):
            insert_ledger(first, "PO-1002")
        insert_ledger(second, "PO-1001")
        with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
            insert_ledger(first, "PO-1004", "INV-1002")
        with repository.sessions() as session:
            entries = list(session.scalars(select(ApprovedInvoice)))
            assert {entry.workspace_id for entry in entries} == {first, second}
            assert len(entries) == 2
        assert len(repository.list_runs(first)) == 1
    finally:
        repository.engine.dispose()


def test_app_previews_bundled_sample_and_real_upload(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'app.db'}")
    app = AppTest.from_file(ROOT / "app.py").run()
    assert not app.exception
    assert not app.error
    assert app.sidebar.title[0].value == "ClearPay"
    assert app.title[0].value == "Process Invoice"
    assert any("Selectable text" in item.value for item in app.caption)
    workspace_id = app.session_state["workspace_id"]

    app.radio(key="invoice_source").set_value("Upload PDF").run()
    scan = SAMPLE_DIR / "F_image_only_scan.pdf"
    app.file_uploader[0].set_value((scan.name, scan.read_bytes(), "application/pdf")).run()
    assert not app.exception
    assert not app.error
    assert app.session_state["workspace_id"] == workspace_id
    assert any("No selectable text" in item.value for item in app.caption)

    app.file_uploader[0].set_value(("invalid.pdf", b"not a PDF", "application/pdf")).run()
    assert not app.exception
    assert "valid PDF" in app.error[0].value
