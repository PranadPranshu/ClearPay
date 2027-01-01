from dataclasses import dataclass

from core.schemas import Decision, RuleOutcome, RuleResult, RuleSeverity


APPROVAL_RULES = frozenset({
    "invoice_number", "invoice_date", "vendor_name", "currency", "net_amount", "tax_amount",
    "total_amount", "invoice_arithmetic", "vendor_match", "vendor_status", "po_match",
    "po_ownership", "po_status", "po_currency", "duplicate_invoice", "po_capacity", "po_amount",
})


@dataclass(frozen=True)
class DecisionResult:
    decision: Decision
    reason: str
    next_action: str


def decide(
    rules: list[RuleResult], *, invoice_number: str | None, po_id: str | None
) -> DecisionResult:
    for rule in rules:
        if rule.outcome == RuleOutcome.FAIL and rule.severity == RuleSeverity.BLOCKING:
            return DecisionResult(
                Decision.BLOCKED, rule.explanation,
                rule.recommended_action or "Resolve the blocking issue before resubmitting.",
            )
    for rule in rules:
        if rule.outcome in (RuleOutcome.FAIL, RuleOutcome.WARNING):
            return DecisionResult(
                Decision.MANUAL_REVIEW, rule.explanation,
                rule.recommended_action or "Resolve the flagged check before approving.",
            )
    passed_ids = {rule.rule_id for rule in rules if rule.outcome == RuleOutcome.PASS}
    if not invoice_number or not po_id or not APPROVAL_RULES.issubset(passed_ids):
        return DecisionResult(
            Decision.MANUAL_REVIEW,
            "One or more required approval checks could not be completed.",
            "Verify the invoice and resolve the skipped checks.",
        )
    amount_rule = next(rule for rule in rules if rule.rule_id == "po_amount")
    tolerance_note = (
        " " + amount_rule.explanation if amount_rule.details.get("signed_variance_paise") else ""
    )
    return DecisionResult(
        Decision.APPROVED,
        f"Invoice {invoice_number} matches purchase order {po_id}. The vendor is active, "
        "the arithmetic and net amount reconcile, and no approved duplicate was found." + tolerance_note,
        "Send the invoice for downstream payment approval.",
    )
