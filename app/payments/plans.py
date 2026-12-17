"""The paid plans Vitalage sells, and their prices.

Amounts are in paise (₹1 = 100 paise), the unit Razorpay uses.
Changing a price here makes a new plan at Razorpay the next time someone
subscribes; people already paying keep the price they signed up at.

on_sale=False shows the plan on the Billing page but nobody can buy it yet.
Family is off sale until adding family members to one account is built.
"""

PLANS = {
    "plus": {"name": "Vitalage Plus", "amount": 19900, "people": 1, "on_sale": True},
    "family": {"name": "Vitalage Family", "amount": 49900, "people": 6, "on_sale": False},
}


def rupees(paise):
    """19900 -> "199", 19950 -> "199.50"."""
    whole, part = divmod(int(paise), 100)
    return "%d" % whole if not part else "%d.%02d" % (whole, part)
