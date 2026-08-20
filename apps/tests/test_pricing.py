"""Server-side rental pricing.

Mirrors RentCar_UI/src/lib/pricing.js and lib/dates.js. The two must agree: the browser shows
the figure, the server is what actually charges it, and a customer seeing one number and being
billed another is the failure this module exists to prevent.
"""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from apps.pricing import billable_days, quote_rental, rate_for_days


class BillableDaysTests(SimpleTestCase):
    """`daysBetween`: any started day counts, and a booking is never zero days."""

    def days(self, hours):
        start = datetime(2027, 3, 1, 10, 0, tzinfo=timezone.utc)
        return billable_days(start, start + timedelta(hours=hours))

    def test_exactly_one_day_is_one_day(self):
        self.assertEqual(self.days(24), 1)

    def test_a_started_day_rounds_up(self):
        self.assertEqual(self.days(25), 2)

    def test_less_than_a_day_still_bills_one(self):
        self.assertEqual(self.days(3), 1)

    def test_a_reversed_range_is_zero(self):
        self.assertEqual(self.days(-5), 0)


class PriceRow:
    """Stand-in for a CarPrice row — rate_for_days only reads attributes."""

    def __init__(self, daily=100, one_to_three=90, three_to_seven=80,
                 seven_to_half=70, half_to_one=60):
        self.daily_price = daily
        self.one_to_three_day = one_to_three
        self.three_to_seven_day = three_to_seven
        self.seven_to_half_month = seven_to_half
        self.half_to_one_month = half_to_one


class RateForDaysTests(SimpleTestCase):
    def test_short_rental_uses_the_first_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 2), 90)

    def test_a_week_uses_the_three_to_seven_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 5), 80)

    def test_a_fortnight_uses_the_seven_to_fifteen_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 10), 70)

    def test_a_month_uses_the_last_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 20), 60)

    def test_longer_than_every_bracket_still_uses_the_last_one(self):
        self.assertEqual(rate_for_days(PriceRow(), 90), 60)

    def test_falls_back_to_the_headline_rate_when_a_bracket_is_unset(self):
        self.assertEqual(rate_for_days(PriceRow(one_to_three=0), 2), 100)

    def test_no_price_row_at_all_yields_nothing(self):
        self.assertIsNone(rate_for_days(None, 3))


class QuoteRentalTests(SimpleTestCase):
    def test_total_is_the_bracket_rate_times_the_billable_days(self):
        start = datetime(2027, 3, 1, 10, 0, tzinfo=timezone.utc)

        quote = quote_rental(PriceRow(), start, start + timedelta(days=5))

        self.assertEqual(quote.days, 5)
        self.assertEqual(quote.daily_rate, 80)
        self.assertEqual(quote.base_total, 400)
        # `total_price` carries the 9% local tax since cover and extras were modelled; the
        # car's own cost is `base_total`.
        self.assertEqual(quote.tax, 36)
        self.assertEqual(quote.total_price, 436)
