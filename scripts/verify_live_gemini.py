from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from sqlalchemy import select

from core.config import SAMPLE_DIR, Settings
from core.extraction import GeminiExtractor
from core.models import ApprovedInvoice
from core.repository import Repository
from core.schemas import Decision, ExecutionStatus, InvoiceExtract, Stage, StageStatus
from core.workflow import WorkflowOrchestrator


def verify(repository: Repository, settings: Settings) -> None:
    repository.initialize()
    workspace_id = repository.create_workspace()
    fixture = SAMPLE_DIR / "A_happy_path.pdf"
    contents = fixture.read_bytes()
    with pymupdf.open(stream=contents, filetype="pdf") as source:
        pdf_text = source[0].get_text()

    workflow = WorkflowOrchestrator(repository, GeminiExtractor(settings))
    print(f"Configured Gemini model: {settings.gemini_model}", flush=True)
    run = workflow.run(workspace_id, fixture.name, contents)
    print(f"Execution: {run.execution_status.value}; decision: {run.final_decision or 'none'}")
    for event in run.stage_events:
        if event["status"] != StageStatus.RUNNING:
            print(f"{event['stage']}: {event['status']}, {event['duration_ms']} ms")
            if event["error_details"]:
                print(event["error_details"])
    if run.execution_status != ExecutionStatus.COMPLETED or run.extracted_invoice is None:
        raise SystemExit("Live Gemini extraction did not complete.")

    invoice = InvoiceExtract.model_validate(run.extracted_invoice)
    observed = (
        invoice.invoice_number, invoice.vendor_name, invoice.po_reference,
        invoice.currency, invoice.net_amount, invoice.tax_amount, invoice.total_amount,
    )
    expected = (
        "INV-1001", "ABC Office Supplies", "PO-1001", "INR",
        Decimal("24500"), Decimal("4410"), Decimal("28910"),
    )
    print(f"Invoice: {invoice.invoice_number}; vendor: {invoice.vendor_name}; PO: {invoice.po_reference}")
    print(f"Net: {invoice.net_amount}; tax: {invoice.tax_amount}; total: {invoice.total_amount}")
    assert all(
        token in pdf_text
        for token in ("INV-1001", "ABC Office Supplies", "PO-1001", "24,500.00", "4,410.00", "28,910.00")
    )
    assert observed == expected, "Live extraction did not match the PDF."
    assert run.final_decision == Decision.APPROVED and run.matched_vendor_id == "V-001"
    assert run.matched_po_id == "PO-1001"
    persisted, = repository.list_runs(workspace_id)
    assert persisted.stage_events == run.stage_events
    assert persisted.final_decision == Decision.APPROVED
    assert [event["stage"] for event in persisted.stage_events if event["status"] == "COMPLETED"] == [
        stage.value for stage in Stage
    ]
    with repository.sessions() as session:
        ledger = session.scalar(select(ApprovedInvoice).where(
            ApprovedInvoice.workspace_id == workspace_id, ApprovedInvoice.run_id == run.run_id
        ))
        assert ledger is not None and ledger.normalised_invoice_number == "inv-1001"
        assert (ledger.net_amount, ledger.tax_amount, ledger.total_amount) == expected[-3:]
    approved = repository.approved_net_by_po(workspace_id)["PO-1001"]
    authorised = next(
        po.authorised_net_amount for po in repository.list_purchase_orders(workspace_id)
        if po.po_id == "PO-1001"
    )
    assert approved == authorised == Decimal("24500")
    print("Verified persisted approval and all stage events. PO-1001 remaining capacity: INR 0.00.")


def main() -> None:
    settings = Settings.load_local()
    if not settings.gemini_api_key or not settings.gemini_model:
        raise SystemExit("Set GEMINI_API_KEY and GEMINI_MODEL in .streamlit/secrets.toml.")
    with TemporaryDirectory(prefix="clearpay-live-") as folder:
        repository = Repository(f"sqlite:///{Path(folder) / 'smoke.db'}")
        try:
            verify(repository, settings)
        finally:
            repository.engine.dispose()


if __name__ == "__main__":
    main()
