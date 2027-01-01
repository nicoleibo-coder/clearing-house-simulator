"""Money is always a whole number of cents. Floats never touch an amount."""

BPS = 10_000  # basis points in 100%


def percent_round_up(cents: int, rate_bps: int) -> int:
    """Return rate_bps of an amount, rounded up so the house is never short a cent."""
    if cents < 0 or rate_bps < 0:
        raise ValueError("amount and rate must not be negative")
    return (cents * rate_bps + BPS - 1) // BPS


def show(cents: int) -> str:
    """Format cents for people: -123456 becomes '-1,234.56'."""
    sign = "-" if cents < 0 else ""
    whole, rest = divmod(abs(cents), 100)
    return f"{sign}{whole:,}.{rest:02d}"
