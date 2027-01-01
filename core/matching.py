import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

from core.billing import allowed_tolerance, available_capacity
from core.money import to_hundredths

from core.models import PurchaseOrder, Vendor
from core.rules import check, skipped
from core.schemas import InvoiceExtract, PurchaseOrderStatus, RuleOutcome, RuleResult, RuleSeverity, VendorStatus


@dataclass(frozen=True)
class MatchResult:
    vendor: Vendor | None
    purchase_order: PurchaseOrder | None
    rules: list[RuleResult]
    candidates: list[dict] = field(default_factory=list)


def normalise_vendor_name(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def normalise_po(value: str) -> str:
    normalised = unicodedata.normalize("NFKC", value).upper().strip()
    normalised = normalised.translate(str.maketrans("‐‑‒–—−", "------"))
    return re.sub(r"\s*-\s*", "-", normalised)


def normalise_tax_id(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).upper().split())


def check_tax_id(invoice: InvoiceExtract, vendor: Vendor) -> RuleResult:
    title = "Vendor tax ID"
    expected = vendor.tax_registration_id
    supplied = invoice.vendor_tax_id.strip() if invoice.vendor_tax_id else ""
    evidence = any(
        item.field_name == "vendor_tax_id" and item.source_excerpt for item in invoice.evidence
    )
    if not expected or (not supplied and not evidence):
        return skipped("vendor_tax_id", title, "Compare available IDs",
                       "There is no pair of supplier tax IDs to compare.")

    observed = normalise_tax_id(supplied)
    if not observed or not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", observed):
        return check(
            "vendor_tax_id", title, expected, supplied or None, passed=False, success="",
            failure="The supplier tax ID evidence is incomplete or ambiguous.",
            action="Verify the supplier tax ID on the original invoice.",
        )
    return check(
        "vendor_tax_id", title, expected, supplied,
        passed=observed == normalise_tax_id(expected),
        success="The supplier tax ID matches the registered vendor.",
        failure="The supplier tax ID conflicts with the registered vendor.",
        action="Investigate the tax ID discrepancy with the vendor master owner.",
        severity=RuleSeverity.BLOCKING,
    )


def rank_candidates(
    invoice: InvoiceExtract, vendor: Vendor, orders: list[PurchaseOrder],
    approved_net: dict[str, Decimal],
) -> list[dict]:
    try:
        incoming = to_hundredths(invoice.net_amount)
    except ValueError:
        return []
    if incoming <= 0:
        return []
    item_tokens = set(normalise_vendor_name(
        " ".join(item.description for item in invoice.line_items or [])
    ).split())
    ranked = []
    for po in orders:
        if (
            po.workspace_id != vendor.workspace_id or po.vendor_id != vendor.vendor_id
            or po.currency != (invoice.currency or "").strip().upper()
        ):
            continue
        authorised = to_hundredths(po.authorised_net_amount)
        prior = to_hundredths(approved_net.get(po.po_id, Decimal(0)))
        remaining = available_capacity(po, prior)
        if not remaining:
            continue
        variance = incoming - (remaining if po.allow_partial_billing else authorised)
        compatible = variance <= 0 if po.allow_partial_billing else abs(variance) <= allowed_tolerance(po, authorised)
        if not compatible:
            continue
        overlap = len(item_tokens & set(normalise_vendor_name(po.description).split()))
        basis = "remaining partial-billing capacity" if po.allow_partial_billing else "authorised net value"
        ranked.append({
            "po_id": po.po_id, "description": po.description, "authorised_paise": authorised,
            "previously_approved_paise": prior, "remaining_paise": remaining,
            "variance_paise": variance, "description_token_overlap": overlap,
            "ranking_explanation": f"Amount compatible with {basis}. {overlap} overlapping item terms.",
        })
    return sorted(ranked, key=lambda row: (
        abs(row["variance_paise"]), -row["description_token_overlap"],
        -row["remaining_paise"], row["po_id"],
    ))


def match_invoice(
    invoice: InvoiceExtract, vendors: list[Vendor], purchase_orders: list[PurchaseOrder],
    *, approved_net: dict[str, Decimal] | None = None,
) -> MatchResult:
    name = normalise_vendor_name(invoice.vendor_name or "")
    vendor_candidates = [
        candidate for candidate in vendors
        if name and name in {
            normalise_vendor_name(alias) for alias in (candidate.legal_name, *candidate.known_aliases)
        }
    ]
    vendor = vendor_candidates[0] if len(vendor_candidates) == 1 else None
    rules = [check(
        "vendor_match", "Vendor identity", "One registered vendor or alias", invoice.vendor_name,
        passed=vendor is not None,
        success=f"Matched {vendor.legal_name} ({vendor.vendor_id})." if vendor else "",
        failure=(
            "The invoice name matches more than one vendor master record."
            if vendor_candidates else "The invoice vendor could not be identified in the vendor master."
        ),
        action="Confirm the supplier against the vendor master.",
    )]
    if vendor is not None:
        rules.append(check(
            "vendor_status", "Vendor status", VendorStatus.ACTIVE.value, vendor.status.value,
            passed=vendor.status == VendorStatus.ACTIVE,
            success="The registered vendor is active.",
            failure=f"The vendor {vendor.legal_name} is inactive.",
            action="Resolve the inactive vendor status before proceeding.",
            severity=RuleSeverity.BLOCKING,
        ))
        rules.append(check_tax_id(invoice, vendor))
    else:
        rules.append(skipped("vendor_status", "Vendor status", "ACTIVE", "Match a vendor first."))
        rules.append(skipped("vendor_tax_id", "Vendor tax ID", "Registered ID", "Match a vendor first."))

    reference = normalise_po(invoice.po_reference or "")
    po_candidates = [po for po in purchase_orders if reference and normalise_po(po.po_id) == reference]
    po = po_candidates[0] if len(po_candidates) == 1 else None
    candidates = []
    if not reference:
        if vendor is not None and vendor.status == VendorStatus.ACTIVE and not any(
            rule.outcome == RuleOutcome.FAIL for rule in rules
        ):
            candidates = rank_candidates(invoice, vendor, purchase_orders, approved_net or {})
        po_failure = (
            f"The invoice has no explicit purchase order reference. "
            f"{len(candidates)} eligible candidate(s) found. Confirm the correct PO."
            if candidates else "The invoice has no explicit purchase order reference and no eligible candidate was found."
        )
    elif po_candidates:
        po_failure = "The purchase order reference matches more than one record."
    else:
        po_failure = f"The referenced purchase order {invoice.po_reference} was not found."

    rules.append(check(
        "po_match", "Explicit purchase order", "One PO matching the invoice reference",
        invoice.po_reference, passed=po is not None,
        success=f"Matched purchase order {po.po_id}." if po else "",
        failure=po_failure,
        action="Confirm the purchase order before approving the invoice.",
    ))
    if po is None:
        rules[-1].details = {"candidates": candidates}
        for rule_id, title, expected in (
            ("po_ownership", "PO ownership", "Matched vendor owns the PO"),
            ("po_status", "PO status", "OPEN"),
            ("po_currency", "PO currency", "Same currency as the invoice"),
        ):
            rules.append(skipped(rule_id, title, expected, "Match an explicit purchase order first."))
        return MatchResult(vendor, po, rules, candidates)

    if vendor is None:
        rules.append(skipped("po_ownership", "PO ownership", po.vendor_id, "Match a vendor first."))
    else:
        rules.append(check(
            "po_ownership", "PO ownership", po.vendor_id, vendor.vendor_id,
            passed=po.vendor_id == vendor.vendor_id,
            success="The matched vendor owns the purchase order.",
            failure=f"Purchase order {po.po_id} belongs to a different vendor.",
            action="Request an invoice with the correct purchase order reference.",
            severity=RuleSeverity.BLOCKING,
        ))
    rules.append(check(
        "po_status", "PO status", PurchaseOrderStatus.OPEN.value, po.status.value,
        passed=po.status == PurchaseOrderStatus.OPEN, success="The purchase order is open.",
        failure=f"Purchase order {po.po_id} is closed.",
        action="Confirm the purchase order status with Procurement.",
        severity=RuleSeverity.BLOCKING,
    ))
    rules.append(check(
        "po_currency", "PO currency", po.currency, invoice.currency,
        passed=(invoice.currency or "").strip().upper() == po.currency,
        success="The invoice and purchase order currencies agree.",
        failure="The invoice and purchase order currencies could not be matched.",
        action="Confirm the invoice and purchase order currencies.",
    ))
    return MatchResult(vendor, po, rules)
