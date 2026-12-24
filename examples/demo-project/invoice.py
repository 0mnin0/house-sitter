"""Invoice totals. Amounts are in cents, tax rates in percent."""


def tax(net_cents, rate_percent):
    return int(net_cents * rate_percent / 100)


def total(lines, rate_percent):
    """lines is a list of (quantity, unit price in cents)."""
    return sum(quantity * price + tax(quantity * price, rate_percent) for quantity, price in lines)
