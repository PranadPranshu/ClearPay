"""Replay bundled PDFs with controlled extraction responses and a fresh SQLite ledger."""
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from core.billing import available_capacity
from core.config import SAMPLE_DIR
from core.models import ApprovedInvoice
from core.money import to_hundredths
from core.repository import Repository
from core.schemas import Decision, InvoiceExtract, LineItem
from core.workflow import WorkflowOrchestrator
from scripts.generate_sample_invoices import INVOICES, Invoice


EXPECTED = (
    Decision.APPROVED, Decision.BLOCKED, Decision.APPROVED, Decision.BLOCKED,
    Decision.APPROVED, Decision.APPROVED, Decision.MANUAL_REVIEW, Decision.MANUAL_REVIEW,
    Decision.APPROVED, Decision.APPROVED, Decision.MANUAL_REVIEW, Decision.MANUAL_REVIEW,
)


def controlled_extract(fixture: Invoice) -> InvoiceExtract:
    items = [
        LineItem(description=description, quantity=qty, unit_price=price, line_total=qty * price)
        for description, qty, price in fixture.items
    ]
    net = sum((item.line_total for item in items), Decimal(0))
    tax = (net * Decimal("0.18")).quantize(Decimal("0.01"))
    return InvoiceExtract(
        invoice_number=fixture.number, invoice_date="2026-12-15",
        vendor_name=fixture.supplier.legal_name, vendor_tax_id=fixture.supplier.tax_id or None,
        po_reference=fixture.po, currency="INR", net_amount=net, tax_amount=tax,
        total_amount=fixture.printed_total if fixture.printed_total is not None else net + tax,
        line_items=items,
    )


def replay(repository: Repository) -> list[dict]:
    workspace = repository.create_workspace()
    orders = {po.po_id: po for po in repository.list_purchase_orders(workspace)}

    def balances(po_ids, amounts):
        return {
            po_id: available_capacity(orders[po_id], to_hundredths(amounts.get(po_id, Decimal(0))))
            for po_id in po_ids
        }

    results = []
    for fixture, expected in zip(INVOICES, EXPECTED, strict=True):
        extracted = controlled_extract(fixture)
        workflow = WorkflowOrchestrator(repository, lambda _: extracted)
        before = repository.approved_net_by_po(workspace)
        start = perf_counter_ns()
        run = workflow.run(workspace, fixture.filename, (SAMPLE_DIR / fixture.filename).read_bytes())
        duration_ms = (perf_counter_ns() - start) / 1_000_000
        after = repository.approved_net_by_po(workspace)
        with repository.sessions() as session:
            ledger = session.get(ApprovedInvoice, (workspace, run.run_id))
            posted_paise = to_hundredths(ledger.net_amount) if ledger is not None else None
        po_ids = [fixture.po] if fixture.po else run.candidate_po_ids
        results.append({
            "fixture": fixture.filename, "expected": expected, "decision": run.final_decision,
            "execution": run.execution_status, "extraction": "controlled_from_fixture_data",
            "reason": run.decision_reason, "rules": run.rule_results,
            "ledger_entry_created": posted_paise is not None, "posted_net_paise": posted_paise, "approved_before_paise": {
                po_id: to_hundredths(before.get(po_id, Decimal(0))) for po_id in po_ids
            }, "approved_after_paise": {
                po_id: to_hundredths(after.get(po_id, Decimal(0))) for po_id in po_ids
            },
            "remaining_before_paise": balances(po_ids, before),
            "remaining_after_paise": balances(po_ids, after),
            "elapsed_including_commit_ms": round(duration_ms, 3),
        })
    return results


if __name__ == "__main__":
    with TemporaryDirectory(prefix="clearpay-replay-") as folder:
        repository = Repository(f"sqlite:///{Path(folder) / 'replay.db'}")
        try:
            repository.initialize()
            results = replay(repository)
            print(json.dumps(results, indent=2))
            if any(result["decision"] != result["expected"] for result in results):
                raise SystemExit(1)
        finally:
            repository.engine.dispose()
