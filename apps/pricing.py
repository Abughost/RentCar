"""Rental pricing — the server-authoritative copy.

`RentCar_UI/src/lib/pricing.js` runs the same arithmetic in the browser so the customer can
see a total before committing, but the browser is not trusted: whatever it displays, the
figures stored on the booking are the ones computed here.

The two implementations have to stay in step. If a bracket moves, change both.

Scope: this prices *the car*. The cover options and extras the checkout screen offers are
front-end concepts with no model behind them (see the note at the top of pricing.js), so they
are deliberately not folded in here — adding them means modelling them first.
"""

from dataclasses import dataclass
from math import ceil

# Length brackets, in the order pricing.js declares them. `key` is the CarPrice column.
TIERS = (
    ('one_to_three_day', 1, 3),
    ('three_to_seven_day', 3, 7),
    ('seven_to_half_month', 7, 15),
    ('half_to_one_month', 15, 30),
)

SECONDS_PER_DAY = 24 * 60 * 60


@dataclass(frozen=True)
class Quote:
    days: int
    daily_rate: int
    total_price: int


def billable_days(pick_up, drop_of):
    """Days charged for a rental.

    Mirrors `daysBetween` in lib/dates.js: any started day counts, so 25 hours is two days,
    and a rental is never billed as zero days. A reversed range is 0 — the serializer rejects
    those before they reach here.
    """
    if not pick_up or not drop_of:
        return 0

    seconds = (drop_of - pick_up).total_seconds()
    if seconds <= 0:
        return 0
    return max(1, ceil(seconds / SECONDS_PER_DAY))


def tier_for_days(days):
    """The bracket a rental of `days` falls into; the longest one for anything above them."""
    if not days or days < 1:
        return TIERS[0][0]

    for key, low, high in TIERS:
        if low <= days <= high:
            return key
    return TIERS[-1][0]


def rate_for_days(price_row, days):
    """Per-day rate for a rental of `days`, or None when the car carries no price row.

    An unset or zero bracket falls back to the headline `daily_price`, which is what the
    seeded fixtures look like for some cars.
    """
    if price_row is None:
        return None

    headline = getattr(price_row, 'daily_price', None)
    tiered = getattr(price_row, tier_for_days(days), None)

    if tiered is not None and tiered > 0:
        return tiered
    return headline


def quote_rental(price_row, pick_up, drop_of):
    """What a booking costs: the bracket rate, the day count, and their product."""
    days = billable_days(pick_up, drop_of)
    rate = rate_for_days(price_row, days) or 0
    return Quote(days=days, daily_rate=rate, total_price=rate * days)
