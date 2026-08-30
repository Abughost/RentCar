"""Rental pricing — the server-authoritative copy.

`RentCar_UI/src/lib/pricing.js` runs the same arithmetic in the browser so the customer can
see a total before committing, but the browser is not trusted: whatever it displays, the
figures stored on the booking are the ones computed here.

The two implementations have to stay in step. If a bracket moves, change both.

Scope: this prices the car, the damage cover, the extras and the local tax. Cover and extras
used to be front-end concepts with no model behind them and were deliberately left out; both
are modelled now (`Rental.Cover` and `apps.models.extras.Extra`), so the arithmetic belongs
here with the rest of it.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from math import ceil, inf

# Length brackets, in the order pricing.js declares them. `key` is the CarPrice column.
TIERS = (
    ('one_to_three_day', 1, 3),
    ('three_to_seven_day', 3, 7),
    ('seven_to_thirty_day', 7, 30),
    ('over_thirty_day', 30, inf),
)

# Flat percentage off `daily_price` a bracket defaults to when an owner leaves it blank —
# never compounded per day. Mirrored in RentCar_UI/src/lib/pricing.js's RECOMMENDED_DISCOUNT.
RECOMMENDED_DISCOUNT = {
    'one_to_three_day': 0.005,
    'three_to_seven_day': 0.01,
    'seven_to_thirty_day': 0.03,
    'over_thirty_day': 0.05,
}


def recommended_tier_price(daily_price, tier_key):
    return round(daily_price * (1 - RECOMMENDED_DISCOUNT[tier_key]))


SECONDS_PER_DAY = 24 * 60 * 60

# Damage cover. Three fixed options, so a dict rather than a table: `standard` is included in
# the rate and `own` is the customer's own policy, which is why both add nothing.
COVER_STANDARD = 'standard'
COVER_ZERO = 'zero'
COVER_OWN = 'own'
COVER_RATES = {COVER_STANDARD: 0, COVER_ZERO: 14, COVER_OWN: 0}

LOCAL_TAX_RATE = Decimal('0.09')


@dataclass(frozen=True)
class Quote:
    # The first three keep their positions and names: every existing caller and test reads
    # them, and this file's contract with them has not changed.
    days: int
    daily_rate: int
    total_price: int
    base_total: int = 0
    cover_total: int = 0
    extras_total: int = 0
    subtotal: int = 0
    tax: int = 0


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


def quote_rental(price_row, pick_up, drop_of, cover=COVER_STANDARD, extra_rates=()):
    """What a booking costs, in full.

    `cover` and `extra_rates` default to the no-op case, so a caller written before they
    existed gets the figures it always did — plus tax, which is new money on every booking
    and is why RentCar_UI's lib/pricing.js has to grow the same 9% line.

    `extra_rates` is an iterable of per-day prices rather than Extra rows, so this module
    stays free of model imports and testable without a database.

    An unrecognised `cover` prices as standard rather than raising: the serializer's choices
    field is what rejects a bad value, and a pricing helper that throws would turn a
    validation error into a 500.
    """
    days = billable_days(pick_up, drop_of)
    rate = rate_for_days(price_row, days) or 0

    base_total = rate * days
    cover_total = COVER_RATES.get(cover, 0) * days
    extras_total = sum(int(r) for r in extra_rates) * days
    subtotal = base_total + cover_total + extras_total
    # ROUND_HALF_UP on a Decimal, not Python's banker's rounding, so a half unit always
    # resolves the way the app's own arithmetic resolves it.
    tax = int((Decimal(subtotal) * LOCAL_TAX_RATE).quantize(Decimal('1'), rounding=ROUND_HALF_UP))

    return Quote(
        days=days,
        daily_rate=rate,
        total_price=subtotal + tax,
        base_total=base_total,
        cover_total=cover_total,
        extras_total=extras_total,
        subtotal=subtotal,
        tax=tax,
    )
