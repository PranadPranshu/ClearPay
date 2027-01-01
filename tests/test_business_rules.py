from datetime import date
from decimal import Decimal

import pytest

from core.decision import decide
from core.matching import match_invoice
from core.reconciliation import normalise_invoice_number, reconcile_invoice
from core.schemas import Decision, LineItem, RuleOutcome, RuleResult, RuleSeverity
from core.validation import validate_invoice


TODAY = date(2027, 1, 1)


@pytest.mark.parametrize(
    ("changes", "check_id"),
    [
        ({"invoice_number": None}, "invoice_number"),
        ({"invoice_date": "2026-13-15"}, "invoice_date"),
        ({"invoice_date": "2027-01-02"}, "invoice_date"),
        ({"currency": "USD"}, "currency"),
        ({"net_amount": Decimal("24500.001")}, "net_amount"),
        ({"tax_amount": None}, "tax_amount"),
        ({"tax_amount": Decimal("-0.01")}, "tax_amount"),
        ({"total_amount": Decimal("28911.01")}, "invoice_arithmetic"),
    ],
)
def test_validation_rejects_unsupported_or_incomplete_fields(invoice, changes, check_id):
    result = validate_invoice(invoice.model_copy(update=changes), today=TODAY)
    rule = next(rule for rule in result.rules if rule.rule_id == check_id)
    assert rule.outcome == RuleOutcome.FAIL
    assert rule.severity == RuleSeverity.REVIEW
    assert rule.recommended_action and rule.expected_value


def test_rounding_boundary_and_incomplete_line_items(invoice):
    parsed = invoice.model_copy(update={
        "total_amount": Decimal("28911.00"),
        "line_items": [LineItem(description="Bundled items")],
    })
    validation = validate_invoice(parsed, today=TODAY)
    results = {rule.rule_id: rule.outcome for rule in validation.rules}
    assert validation.net_paise == 2_450_000
    assert validation.tax_paise == 441_000
    assert validation.total_paise == 2_891_100
    assert results["invoice_arithmetic"] == RuleOutcome.PASS
    assert results["line_item_arithmetic"] == RuleOutcome.SKIPPED


@pytest.mark.parametrize(
    "line",
    [
        LineItem(description="Wrong subtotal", line_total="24000"),
        LineItem(description="Wrong unit arithmetic", quantity="2", unit_price="12500", line_total="24500"),
    ],
)
def test_complete_line_items_reconcile(invoice, line):
    result = validate_invoice(invoice.model_copy(update={"line_items": [line]}), today=TODAY)
    assert result.rules[-1].rule_id == "line_item_arithmetic"
    assert result.rules[-1].outcome == RuleOutcome.FAIL


@pytest.mark.parametrize(
    ("changes", "rule_id", "outcome", "severity"),
    [
        ({"vendor_name": "  aBc OFFICE  "}, "vendor_match", RuleOutcome.PASS, RuleSeverity.INFO),
        ({"po_reference": " po – 1001 "}, "po_match", RuleOutcome.PASS, RuleSeverity.INFO),
        ({"vendor_name": "Unregistered"}, "vendor_match", RuleOutcome.FAIL, RuleSeverity.REVIEW),
        ({"vendor_name": "Archive Print"}, "vendor_status", RuleOutcome.FAIL, RuleSeverity.BLOCKING),
        ({"vendor_tax_id": "DEMO-TAX-OTHER-001"}, "vendor_tax_id", RuleOutcome.FAIL, RuleSeverity.BLOCKING),
        ({"vendor_tax_id": "DEMO-TAX-???"}, "vendor_tax_id", RuleOutcome.FAIL, RuleSeverity.REVIEW),
        ({"po_reference": "PO-1004"}, "po_ownership", RuleOutcome.FAIL, RuleSeverity.BLOCKING),
        ({"po_reference": None}, "po_match", RuleOutcome.FAIL, RuleSeverity.REVIEW),
        ({"po_reference": "PO-9999"}, "po_match", RuleOutcome.FAIL, RuleSeverity.REVIEW),
        ({"po_reference": "PO-1008"}, "po_status", RuleOutcome.FAIL, RuleSeverity.BLOCKING),
        ({"currency": "EUR"}, "po_currency", RuleOutcome.FAIL, RuleSeverity.REVIEW),
    ],
)
def test_matches_vendor_and_explicit_purchase_order(
    invoice, demo_workspace, changes, rule_id, outcome, severity,
):
    repository, workspace_id = demo_workspace
    matches = match_invoice(
        invoice.model_copy(update=changes),
        repository.list_vendors(workspace_id), repository.list_purchase_orders(workspace_id),
    )
    rule = next(rule for rule in matches.rules if rule.rule_id == rule_id)
    assert (rule.outcome, rule.severity) == (outcome, severity)


@pytest.mark.parametrize(
    ("po_id", "net_paise", "prior", "duplicate", "expected"),
    [
        ("PO-1001", 2_450_000, "0", False, Decision.APPROVED),
        ("PO-1001", 2_450_000, "0", True, Decision.BLOCKED),
        ("PO-1001", 2_450_000, "24500", False, Decision.BLOCKED),
        ("PO-1002", 10_000_000, "0", False, Decision.APPROVED),
        ("PO-1003", 5_020_000, "0", False, Decision.APPROVED),
    ],
)
def test_financial_decisions_use_exact_net_and_ledger(
    invoice, demo_workspace, po_id, net_paise, prior, duplicate, expected,
):
    repository, workspace_id = demo_workspace
    net = Decimal(net_paise).scaleb(-2)
    extracted = invoice.model_copy(update={
        "po_reference": po_id, "net_amount": net, "total_amount": net + invoice.tax_amount,
    })
    validation = validate_invoice(extracted, today=TODAY)
    matching = match_invoice(
        extracted, repository.list_vendors(workspace_id), repository.list_purchase_orders(workspace_id),
    )
    reconciliation = reconcile_invoice(
        matching, validation.net_paise, invoice_number=extracted.invoice_number,
        duplicate=duplicate, previously_approved=Decimal(prior),
    )
    result = decide(
        validation.rules + matching.rules + reconciliation,
        invoice_number=extracted.invoice_number, po_id=po_id,
    )
    assert result.decision == expected
    assert result.reason and result.next_action


def test_blocking_overrides_review_and_missing_required_checks():
    review = RuleResult(
        rule_id="invoice_date", title="Date", outcome=RuleOutcome.FAIL,
        severity=RuleSeverity.REVIEW, explanation="The invoice date is missing.",
    )
    block = RuleResult(
        rule_id="po_status", title="Status", outcome=RuleOutcome.FAIL,
        severity=RuleSeverity.BLOCKING, explanation="The purchase order is closed.",
    )
    blocked = decide([review, block], invoice_number="INV-1", po_id="PO-1")
    assert blocked.decision == Decision.BLOCKED
    assert blocked.reason == block.explanation
    assert decide([], invoice_number="INV-1", po_id="PO-1").decision == Decision.MANUAL_REVIEW
    assert normalise_invoice_number(" INV/1 ") == "inv/1"
    assert normalise_invoice_number("INV/1") != normalise_invoice_number("INV-1")
