"""Prices for the web shop."""


def bulk_price(unit_price, quantity):
    """The price of an order. Orders of 10 or more get 10% off, and orders of
    50 or more get 20% off."""
    total = unit_price * quantity
    if quantity >= 50:
        total = total * 0.8
    elif quantity >= 10:
        total = total * 0.9
    return round(total, 2)
