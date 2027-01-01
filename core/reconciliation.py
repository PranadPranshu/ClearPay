from decimal import Decimal

from core.matching import MatchResult
from core.billing import available_capacity, allowed_tolerance
from core.money import format_paise, to_hundredths
from core.rules import check, skipped
from core.schemas import RuleOutcome, RuleResult, RuleSeverity


def normalise_invoice_number(value: str) -> str:
    return value.strip().casefold()


def reconcile_invoice(
    match: MatchResult,
    net_paise: int | None,
    *,
    invoice_number: str | None,
    duplicate: bool,
    previously_approved: Decimal,
) -> list[RuleResult]:
    vendor = match.vendor
    po = match.purchase_order
    rules = []
    if not invoice_number or not invoice_number.strip() or vendor is None:
        rules.append(skipped(
            "duplicate_invoice", "Approved duplicate check", "No approved invoice with the same ID",
            "A matched vendor and invoice number are needed for duplicate checking.",
        ))
    else:
        rules.append(check(
            "duplicate_invoice", "Approved duplicate check", "No approved invoice with the same ID",
            "Previously approved" if duplicate else "No prior approval",
            passed=not duplicate,
            success="No approved duplicate was found for this vendor.",
            failure=f"Invoice {invoice_number} has already been approved for {vendor.legal_name}.",
            action="Investigate a potential duplicate payment before proceeding.",
            severity=RuleSeverity.BLOCKING,
        ))

    prerequisite_ids = {"po_ownership", "po_status", "po_currency"}
    passed_ids = {rule.rule_id for rule in match.rules if rule.outcome == RuleOutcome.PASS}
    if po is None or not prerequisite_ids.issubset(passed_ids):
        rules.extend((
            skipped("po_capacity", "PO billing capacity", "Unused PO billing capacity",
                    "Confirm the purchase order, vendor ownership, status, and currency."),
            skipped("po_amount", "PO net amount", "Exact net match",
                    "Confirm the purchase order and its currency before comparing amounts."),
        ))
        return rules

    authorised = to_hundredths(po.authorised_net_amount)
    used = to_hundredths(previously_approved)
    available = available_capacity(po, used)
    projected = used + net_paise if net_paise is not None else None
    details = {
        "authorised_paise": authorised,
        "previously_approved_paise": used,
        "incoming_paise": net_paise,
        "remaining_before_paise": available,
        "projected_paise": projected,
        "excess_paise": max(0, projected - authorised) if projected is not None else None,
        "remaining_after_paise": available,
        "approved_after_paise": used,
        "approved_overage_paise": max(0, used - authorised),
        "partial_billing": po.allow_partial_billing,
    }
    capacity_ok = available > 0
    failure = f"An earlier approval has exhausted the billing capacity for {po.po_id}."
    if po.allow_partial_billing and net_paise is not None and net_paise > available:
        capacity_ok = False
        failure = (
            f"Projected billing of {format_paise(projected)} exceeds the authorised "
            f"{format_paise(authorised)} by {format_paise(projected - authorised)}. "
            f"Previously approved billing remains {format_paise(used)}."
        )
    rules.append(check(
        "po_capacity", "PO billing capacity", "Sufficient purchase order capacity",
        format_paise(available), passed=capacity_ok, success="The PO has capacity for this billing policy.",
        failure=failure, action="Check previously approved invoices and contact Procurement.",
        severity=RuleSeverity.BLOCKING,
    ))
    rules[-1].details = details
    if net_paise is None:
        rules.append(skipped("po_amount", "PO net amount", format_paise(authorised),
                             "A valid invoice net amount is needed for comparison."))
        return rules

    if po.allow_partial_billing:
        rules.append(check(
            "po_amount", "PO net amount", format_paise(available), format_paise(net_paise),
            passed=0 < net_paise <= available,
            success=f"Projected cumulative billing is {format_paise(projected)}.",
            failure=failure, action="Review the remaining authorised balance.",
            severity=RuleSeverity.BLOCKING if net_paise > available else RuleSeverity.REVIEW,
        ))
        return rules

    variance = net_paise - authorised
    tolerance = allowed_tolerance(po, authorised)
    percent = Decimal(variance) * 100 / authorised if authorised else Decimal(0)
    success = (
        f"The PO tolerance policy allows a variance of {format_paise(variance)} "
        f"({percent:.4f}%, limit {format_paise(tolerance)})."
        if variance else "The invoice net amount exactly matches the authorised PO net amount."
    )
    rules.append(check(
        "po_amount", "PO net amount", format_paise(authorised), format_paise(net_paise),
        passed=abs(variance) <= tolerance, success=success,
        failure=f"The variance of {format_paise(variance)} ({percent:.4f}%) "
                f"exceeds the PO tolerance of {format_paise(tolerance)}.",
        action="Review the invoice net amount against the PO tolerance policy.",
    ))
    rules[-1].details = {
        "signed_variance_paise": variance, "absolute_variance_paise": abs(variance),
        "variance_percent": f"{percent:.4f}", "allowed_tolerance_paise": tolerance,
        "within_tolerance": abs(variance) <= tolerance,
    }
    return rules
