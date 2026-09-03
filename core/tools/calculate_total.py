"""Calculator tool: accurate delivered-cost arithmetic for the agent."""

from __future__ import annotations


def calculate_total_cost(
    price: float,
    *,
    shipping: float = 0.0,
    tax: float = 0.0,
    discount: float = 0.0,
) -> dict:
    """Compute the delivered cost = price + shipping + tax - discount.

    The LLM is unreliable at mental arithmetic, so we hand it this small
    calculator rather than trusting it to sum numbers itself.

    Args:
        price: Listed price in RM.
        shipping: Shipping cost in RM.
        tax: Tax in RM.
        discount: Voucher/discount amount in RM to subtract.

    Returns:
        A breakdown dict ending in ``total``.
    """
    total = price + shipping + tax - discount
    return {
        "price": price,
        "shipping": shipping,
        "tax": tax,
        "discount": discount,
        "total": total,
    }
