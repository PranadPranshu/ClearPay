from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from core.money import format_paise, to_hundredths
from core.rules import check, skipped
from core.schemas import InvoiceExtract, RuleResult


ROUNDING_TOLERANCE_PAISE = 100
MAX_INVOICE_AGE_DAYS = 730


@dataclass(frozen=True)
class ValidationResult:
    net_paise: int | None
    tax_paise: int | None
    total_paise: int | None
    rules: list[RuleResult]


def required_text(rule_id: str, title: str, value: str | None) -> RuleResult:
    return check(
        rule_id, title, "Present", value,
        passed=bool(value and value.strip()),
        success=f"{title} is present.",
        failure=f"{title} is missing.",
        action=f"Confirm {title.lower()} with the supplier.",
    )


def validate_date(invoice_date: str | None, today: date) -> RuleResult:
    parsed = None
    if invoice_date:
        try:
            parsed = date.fromisoformat(invoice_date.strip())
        except ValueError:
            pass
    earliest = today - timedelta(days=MAX_INVOICE_AGE_DAYS)
    return check(
        "invoice_date", "Invoice date", f"{earliest.isoformat()} to {today.isoformat()}",
        invoice_date,
        passed=parsed is not None and parsed.isoformat() == invoice_date.strip()
        and earliest <= parsed <= today,
        success="The invoice date is valid and within the supported date range.",
        failure="The invoice date is missing, invalid, or outside the supported date range.",
        action="Verify the invoice date before approving.",
    )


def validate_amount(
    rule_id: str, title: str, amount: Decimal | None, *, minimum_paise: int
) -> tuple[int | None, RuleResult]:
    paise = None
    if amount is not None:
        try:
            paise = to_hundredths(amount)
        except ValueError:
            pass
    is_valid = paise is not None and paise >= minimum_paise
    expected = f"At least {format_paise(minimum_paise)}, with whole-paise precision"
    result = check(
        rule_id, title, expected, str(amount) if amount is not None else None,
        passed=is_valid,
        success=f"{title} is present and in range.",
        failure=f"{title} is missing or outside the supported amount or precision.",
        action=f"Confirm the stated {title.lower()} with the supplier.",
    )
    return paise if is_valid else None, result


def validate_line_items(
    invoice: InvoiceExtract, net_paise: int | None, tolerance: int
) -> RuleResult:
    rule_id, title, expected = "line_item_arithmetic", "Line-item arithmetic", (
        "Complete line totals agree with the invoice net amount"
    )
    if not invoice.line_items:
        return skipped(rule_id, title, expected, "No line items were reliably extracted.")

    line_totals = []
    for line in invoice.line_items:
        if line.line_total is None:
            continue
        try:
            line_total = to_hundredths(line.line_total)
            if line.quantity is not None and line.unit_price is not None:
                per_unit = to_hundredths(line.unit_price)
                quantity = line.quantity
                if quantity.copy_abs() > Decimal("1000000000") or quantity.as_tuple().exponent < -9:
                    raise ValueError("Quantity is outside the supported precision")
                numerator, denominator = quantity.as_integer_ratio()
                difference = abs(per_unit * numerator - line_total * denominator)
                if difference > tolerance * denominator:
                    return check(
                        rule_id, title, "Quantity × unit price equals line total", line.description,
                        passed=False, success="",
                        failure="A line total disagrees with its quantity and unit price.",
                        action="Verify the item quantities and prices on the PDF.",
                    )
        except ValueError:
            return check(
                rule_id, title, "Supported quantities and whole-paise amounts", line.description,
                passed=False, success="", failure="A line item uses unsupported precision or range.",
                action="Verify the item quantities and amounts on the PDF.",
            )
        line_totals.append(line_total)

    if len(line_totals) != len(invoice.line_items) or net_paise is None:
        return skipped(rule_id, title, expected, "Line totals or the invoice net are incomplete.")
    line_sum = sum(line_totals)
    return check(
        rule_id, title, format_paise(net_paise), format_paise(line_sum),
        passed=abs(line_sum - net_paise) <= tolerance,
        success="The line totals reconcile with the invoice net amount.",
        failure="The line totals do not reconcile with the invoice net amount.",
        action="Verify the invoice line totals and subtotal.",
    )


def validate_invoice(
    invoice: InvoiceExtract,
    *,
    today: date | None = None,
    rounding_tolerance_paise: int = ROUNDING_TOLERANCE_PAISE,
) -> ValidationResult:
    today = today if today is not None else datetime.now(UTC).date()
    net, net_rule = validate_amount("net_amount", "Net amount", invoice.net_amount, minimum_paise=1)
    tax, tax_rule = validate_amount("tax_amount", "Tax amount", invoice.tax_amount, minimum_paise=0)
    total, total_rule = validate_amount(
        "total_amount", "Grand total", invoice.total_amount, minimum_paise=1
    )
    currency = invoice.currency.strip().upper() if invoice.currency else None
    rules = [
        required_text("invoice_number", "Invoice number", invoice.invoice_number),
        validate_date(invoice.invoice_date, today),
        required_text("vendor_name", "Vendor name", invoice.vendor_name),
        check(
            "currency", "Invoice currency", "INR", invoice.currency,
            passed=currency == "INR", success="The invoice is denominated in INR.",
            failure="The invoice currency is missing or unsupported.",
            action="Confirm the currency or reconcile the invoice manually.",
        ),
        net_rule, tax_rule, total_rule,
    ]
    if net is None or tax is None or total is None:
        rules.append(skipped(
            "invoice_arithmetic", "Invoice arithmetic", "Net + tax = grand total",
            "The net, tax, and grand total must be available and valid before comparison.",
        ))
    else:
        rules.append(check(
            "invoice_arithmetic", "Invoice arithmetic", format_paise(net + tax), format_paise(total),
            passed=abs(net + tax - total) <= rounding_tolerance_paise,
            success="Net plus tax equals the grand total within the rounding tolerance.",
            failure="Net plus tax differs from the grand total beyond the rounding tolerance.",
            action="Verify the net amount, tax, and grand total on the invoice.",
        ))
    rules.append(validate_line_items(invoice, net, rounding_tolerance_paise))
    return ValidationResult(net, tax, total, rules)
