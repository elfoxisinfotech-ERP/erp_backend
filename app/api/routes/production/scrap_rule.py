from decimal import Decimal

from app.api.routes.invoice.gst import qty

DEFAULT_SCRAP_PERCENT = Decimal("5")
_THOUSANDTH = Decimal("0.001")


def department_percent(stage_percent, operation_percent) -> Decimal:
    """A recipe percent wins. A blank recipe uses the department default, then 5."""
    if stage_percent is not None:
        return qty(stage_percent)
    if operation_percent is not None:
        return qty(operation_percent)
    return DEFAULT_SCRAP_PERCENT


def allowance_scrap(original, percent) -> Decimal:
    """Scrap taken off the original job quantity, not off what the previous department passed on."""
    amount = qty(original) * qty(percent) / Decimal("100")
    return amount.quantize(_THOUSANDTH)


def finish_good(original, earlier_scrap, logged_scrap, percent) -> Decimal:
    """Good this department must finish. Logged scrap replaces the allowance."""
    original = qty(original)
    arrived = original - qty(earlier_scrap)
    if arrived < 0:
        arrived = Decimal("0")
    logged = qty(logged_scrap)
    scrap = logged if logged > 0 else allowance_scrap(original, percent)
    good = arrived - scrap
    if good < 0:
        good = Decimal("0")
    return good
