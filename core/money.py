from decimal import Decimal


def to_hundredths(value: Decimal) -> int:
    """Convert exactly to minor units and reject values outside the ledger's range."""
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("Expected a finite Decimal")
    if value < Decimal("-92233720368547758.08") or value > Decimal("92233720368547758.07"):
        raise ValueError("Amount is outside the supported range")
    if value and value.adjusted() < -2:
        raise ValueError("Amount has sub-cent precision")
    numerator, denominator = value.as_integer_ratio()
    units, remainder = divmod(numerator * 100, denominator)
    if remainder or not -(2**63) <= units < 2**63:
        raise ValueError("Amount is outside the supported range or has sub-cent precision")
    return units


def format_paise(amount: int, currency: str = "INR") -> str:
    return f"{currency} {Decimal(amount).scaleb(-2):,.2f}"
