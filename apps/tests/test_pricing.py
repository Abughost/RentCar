"""Server-side rental pricing.

Mirrors RentCar_UI/src/lib/pricing.js and lib/dates.js. The two must agree: the browser shows
the figure, the server is what actually charges it, and a customer seeing one number and being
billed another is the failure this module exists to prevent.
"""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from apps.pricing import billable_days, quote_rental, rate_for_days, recommended_tier_price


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
                 seven_to_thirty=70, over_thirty=60):
        self.daily_price = daily
        self.one_to_three_day = one_to_three
        self.three_to_seven_day = three_to_seven
        self.seven_to_thirty_day = seven_to_thirty
        self.over_thirty_day = over_thirty


class RateForDaysTests(SimpleTestCase):
    def test_short_rental_uses_the_first_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 2), 90)

    def test_a_week_uses_the_three_to_seven_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 5), 80)

    def test_ten_days_uses_the_seven_to_thirty_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 10), 70)

    def test_twenty_five_days_also_uses_the_seven_to_thirty_bracket(self):
        # Regression guard for the merge: this used to be its own 15-30 bracket
        # (half_to_one_month) — it must now resolve to the same merged rate as day 10.
        self.assertEqual(rate_for_days(PriceRow(), 25), 70)

    def test_past_thirty_days_uses_the_over_thirty_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 35), 60)

    def test_a_very_long_rental_still_uses_the_over_thirty_bracket(self):
        self.assertEqual(rate_for_days(PriceRow(), 90), 60)

    def test_falls_back_to_the_headline_rate_when_a_bracket_is_unset(self):
        self.assertEqual(rate_for_days(PriceRow(one_to_three=0), 2), 100)

    def test_no_price_row_at_all_yields_nothing(self):
        self.assertIsNone(rate_for_days(None, 3))


class RecommendedTierPriceTests(SimpleTestCase):
    def test_every_bracket_off_a_round_daily_price(self):
        self.assertEqual(recommended_tier_price(200, 'one_to_three_day'), 199)
        self.assertEqual(recommended_tier_price(200, 'three_to_seven_day'), 198)
        self.assertEqual(recommended_tier_price(200, 'seven_to_thirty_day'), 194)
        self.assertEqual(recommended_tier_price(200, 'over_thirty_day'), 190)

    def test_rounds_a_daily_price_that_does_not_divide_evenly(self):
        self.assertEqual(recommended_tier_price(333, 'one_to_three_day'), 331)
        self.assertEqual(recommended_tier_price(333, 'three_to_seven_day'), 330)
        self.assertEqual(recommended_tier_price(333, 'seven_to_thirty_day'), 323)
        self.assertEqual(recommended_tier_price(333, 'over_thirty_day'), 316)

    def test_a_zero_daily_price_recommends_zero_everywhere(self):
        self.assertEqual(recommended_tier_price(0, 'over_thirty_day'), 0)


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
