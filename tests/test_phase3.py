from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pymupdf
import pytest

from core.billing import allowed_tolerance
from core.config import SAMPLE_DIR
from core.documents import extract_page_text
from core.extraction import parse_invoice_response
from core.matching import match_invoice
from core.models import ApprovedInvoice
from core.reconciliation import reconcile_invoice
from core.schemas import Decision, PurchaseOrderStatus
from core.workflow import WorkflowOrchestrator
from scripts.generate_sample_invoices import INVOICES
from scripts.replay_scenarios import controlled_extract, replay


def test_full_replay_and_approved_ledger(demo_workspace):
    repository, _ = demo_workspace
    rows = {result["fixture"].split("_")[0]: result for result in replay(repository)}
    assert all(row["expected"] == row["decision"] for row in rows.values())
    assert rows["C1"]["approved_after_paise"]["PO-1002"] == 6_000_000
    assert rows["C2"]["remaining_after_paise"]["PO-1002"] == 4_000_000
    assert not rows["C2"]["ledger_entry_created"]
    capacity = next(rule["details"] for rule in rows["C2"]["rules"] if rule["rule_id"] == "po_capacity")
    assert capacity["projected_paise"] == 11_000_000
    assert capacity["excess_paise"] == 1_000_000
    assert rows["C3"]["remaining_after_paise"]["PO-1002"] == 0
    assert rows["D1"]["approved_after_paise"]["PO-1003"] == 5_020_000
    assert rows["D1"]["remaining_after_paise"]["PO-1003"] == 0
    assert not rows["D2"]["ledger_entry_created"]
    assert not rows["H"]["ledger_entry_created"]
    assert not rows["I"]["ledger_entry_created"]


@pytest.mark.parametrize(("amount", "passed"), [
    (5_000_000, True), (5_020_000, True), (5_050_000, True),
    (5_050_001, False), (4_950_000, True), (4_949_999, False),
])
def test_tolerance_boundaries(demo_workspace, invoice, amount, passed):
    repo, workspace = demo_workspace
    match = match_invoice(invoice.model_copy(update={"po_reference": "PO-1003"}),
                          repo.list_vendors(workspace), repo.list_purchase_orders(workspace))
    rules = reconcile_invoice(match, amount, invoice_number=invoice.invoice_number,
                              duplicate=False, previously_approved=Decimal(0))
    assert rules[-1].details["allowed_tolerance_paise"] == 50_000
    assert rules[-1].details["within_tolerance"] is passed


def test_limits_floor_to_whole_paise(demo_workspace):
    repo, workspace = demo_workspace
    po = next(po for po in repo.list_purchase_orders(workspace) if po.po_id == "PO-1003")
    assert allowed_tolerance(po, 101) == 1
    assert allowed_tolerance(po, 20_000_000) == 50_000


@pytest.mark.parametrize(("partial", "used", "net"), [(True, "100000", "50"), (False, "49500", "50000")])
def test_approval_exhausts_capacity(demo_workspace, invoice, partial, used, net):
    repo, workspace = demo_workspace
    po_id = "PO-1002" if partial else "PO-1003"
    match = match_invoice(invoice.model_copy(update={"po_reference": po_id}),
                          repo.list_vendors(workspace), repo.list_purchase_orders(workspace))
    rules = reconcile_invoice(match, int(net) * 100, invoice_number=invoice.invoice_number,
                              duplicate=False, previously_approved=Decimal(used))
    capacity = next(rule for rule in rules if rule.rule_id == "po_capacity")
    assert capacity.outcome == "FAIL"
    assert capacity.severity == "BLOCKING"


def test_candidate_filters_and_order(demo_workspace):
    repo, workspace = demo_workspace
    invoice = controlled_extract(next(item for item in INVOICES if item.filename.startswith("E_")))
    vendors = repo.list_vendors(workspace)
    orders = repo.list_purchase_orders(workspace)
    kwargs = {"approved_net": {"PO-1004": Decimal(30000)}}
    assert [row["po_id"] for row in match_invoice(invoice, vendors, orders).candidates] == ["PO-1004", "PO-1005"]
    result = match_invoice(invoice, vendors, orders, **kwargs)
    assert [row["po_id"] for row in result.candidates] == ["PO-1005"]
    assert result.purchase_order is None
    po = next(order for order in orders if order.po_id == "PO-1005")
    for attribute, excluded in (("status", PurchaseOrderStatus.CLOSED), ("currency", "USD"),
                               ("vendor_id", "V-999"), ("workspace_id", "different-workspace")):
        original = getattr(po, attribute)
        setattr(po, attribute, excluded)
        assert match_invoice(invoice, vendors, orders, **kwargs).candidates == []
        setattr(po, attribute, original)
    unknown = invoice.model_copy(update={"po_reference": "UNKNOWN"})
    assert match_invoice(unknown, vendors, orders).candidates == []


def test_one_candidate_still_requires_review_and_details_persist(demo_workspace):
    repo, workspace = demo_workspace
    fixture = next(item for item in INVOICES if item.filename.startswith("E_"))
    invoice = controlled_extract(fixture)
    with repo.sessions.begin() as session:
        from core.models import PurchaseOrder
        session.get(PurchaseOrder, (workspace, "PO-1004")).status = PurchaseOrderStatus.CLOSED
    run = WorkflowOrchestrator(repo, lambda _: invoice).run(
        workspace, fixture.filename, (SAMPLE_DIR / fixture.filename).read_bytes()
    )
    assert run.final_decision == Decision.MANUAL_REVIEW
    saved = repo.list_runs(workspace)[0]
    assert saved.candidate_po_ids == ["PO-1005"]
    rule = next(rule for rule in saved.rule_results if rule["rule_id"] == "po_match")
    assert rule["details"]["candidates"][0]["remaining_paise"] == 3_000_000


@pytest.mark.parametrize("same_number", [False, True])
def test_concurrent_partial_billing_and_duplicate(demo_workspace, happy_pdf, same_number):
    repo, workspace = demo_workspace
    fixture = next(item for item in INVOICES if item.filename.startswith("C1_"))
    invoice = controlled_extract(fixture)
    barrier = Barrier(2, timeout=5)

    def submit(index):
        def extract(_):
            barrier.wait()
            return invoice.model_copy(update={"invoice_number": "C-1" if same_number else f"C-{index}"})
        return WorkflowOrchestrator(repo, extract).run(workspace, f"{index}.pdf", happy_pdf)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, range(2)))
    assert {run.final_decision for run in results} == {Decision.APPROVED, Decision.BLOCKED}
    assert repo.approved_net_by_po(workspace) == {"PO-1002": Decimal("60000")}
    with repo.sessions() as session:
        from sqlalchemy import select
        assert len(list(session.scalars(select(ApprovedInvoice)))) == 1
    blocked = next(run for run in results if run.final_decision == Decision.BLOCKED)
    assert ("already been approved" if same_number else "Projected billing") in blocked.decision_reason


def test_text_route_preserves_layout_and_mixed_goes_multimodal(happy_pdf):
    scan = (SAMPLE_DIR / "F_image_only_scan.pdf").read_bytes()
    text = extract_page_text(happy_pdf)
    assert "--- PDF page 1 ---" in text and "Executive desk organiser" in text
    assert "28,910.00" in text
    assert extract_page_text(scan) is None
    with pymupdf.open(stream=happy_pdf, filetype="pdf") as combined:
        with pymupdf.open(stream=scan, filetype="pdf") as scanned:
            combined.insert_pdf(scanned)
        assert extract_page_text(combined.tobytes()) is None


def test_missing_number_and_printed_incorrect_total():
    h = extract_page_text((SAMPLE_DIR / "H_missing_invoice_number.pdf").read_bytes())
    i = extract_page_text((SAMPLE_DIR / "I_incorrect_arithmetic.pdf").read_bytes())
    assert "Invoice no." not in h and "PO-1010" in h
    assert "12,500.00" in i and "11,800.00" not in i
    invoice = parse_invoice_response('{"invoice_number":null,"net_amount":"10000","tax_amount":"1800","total_amount":"12500"}')
    assert invoice.invoice_number is None
    assert invoice.total_amount == Decimal("12500")
