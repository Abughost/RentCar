"""Damage cover, extras and tax — the checkout screen's arithmetic."""

from datetime import timedelta
from decimal import Decimal

from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.models import Extra, Rental
from apps.pricing import COVER_RATES, LOCAL_TAX_RATE, quote_rental
from apps.tests.factories import make_car, make_profile, make_user


class ExtraCatalogueTests(APITestCase):
    def test_seed_migration_loaded_the_four_extras(self):
        codes = set(Extra.objects.values_list('code', flat=True))

        self.assertEqual(codes, {'second_driver', 'unlimited_km', 'child_seat', 'delivery'})

    def test_seeded_rates_match_the_design(self):
        rates = dict(Extra.objects.values_list('code', 'price_per_day'))

        self.assertEqual(rates, {
            'second_driver': 6, 'unlimited_km': 9, 'child_seat': 5, 'delivery': 11,
        })

    def test_catalogue_is_readable_anonymously(self):
        res = self.client.get('/en/api/v1/extras')

        self.assertEqual(res.status_code, 200)
        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        self.assertEqual(len(rows), 4)


class FakePrice:
    daily_price = 100
    one_to_three_day = 100
    three_to_seven_day = 100
    seven_to_half_month = 100
    half_to_one_month = 100


class CoverAndExtrasPricingTests(SimpleTestCase):
    def span(self, days):
        start = timezone.now() + timedelta(days=1)
        return start, start + timedelta(days=days)

    def test_standard_cover_adds_nothing(self):
        self.assertEqual(quote_rental(FakePrice(), *self.span(5), cover='standard').cover_total, 0)

    def test_own_cover_adds_nothing(self):
        self.assertEqual(quote_rental(FakePrice(), *self.span(5), cover='own').cover_total, 0)

    def test_zero_cover_costs_fourteen_a_day(self):
        self.assertEqual(COVER_RATES['zero'], 14)
        self.assertEqual(quote_rental(FakePrice(), *self.span(5), cover='zero').cover_total, 70)

    def test_extras_scale_with_days(self):
        q = quote_rental(FakePrice(), *self.span(5), extra_rates=(6, 9))

        self.assertEqual(q.extras_total, 75)

    def test_tax_is_nine_percent_of_the_subtotal(self):
        self.assertEqual(LOCAL_TAX_RATE, Decimal('0.09'))

        q = quote_rental(FakePrice(), *self.span(5), cover='zero', extra_rates=(6,))

        # base 500 + cover 70 + extras 30 = 600; 9% = 54
        self.assertEqual(q.subtotal, 600)
        self.assertEqual(q.tax, 54)
        self.assertEqual(q.total_price, 654)

    def test_tax_rounds_half_up(self):
        # 1 day at 100 plus a 5/day extra: subtotal 105, 9% = 9.45 -> 9.
        q = quote_rental(FakePrice(), *self.span(1), extra_rates=(5,))
        self.assertEqual(q.subtotal, 105)
        self.assertEqual(q.tax, 9)

        # 1 day at 100 plus a 50/day extra: subtotal 150, 9% = 13.5 -> 14, not 13.
        q = quote_rental(FakePrice(), *self.span(1), extra_rates=(50,))
        self.assertEqual(q.subtotal, 150)
        self.assertEqual(q.tax, 14)

    def test_defaults_match_the_old_signature_plus_tax(self):
        q = quote_rental(FakePrice(), *self.span(5))

        self.assertEqual(q.daily_rate, 100)
        self.assertEqual(q.base_total, 500)
        self.assertEqual(q.cover_total, 0)
        self.assertEqual(q.extras_total, 0)
        self.assertEqual(q.total_price, 545)

    def test_unknown_cover_is_treated_as_standard(self):
        self.assertEqual(quote_rental(FakePrice(), *self.span(5), cover='nonsense').cover_total, 0)


class BookingWithExtrasTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000140')
        cls.renter = make_user('998900000141')
        cls.profile = make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640', daily_price=100)

    def setUp(self):
        self.client.force_authenticate(user=self.renter)

    def body(self, **extra):
        start = timezone.now() + timedelta(days=1)
        return {
            'car': str(self.car.id),
            'pick_up_location': 'Chilonzor',
            'drop_of_location': 'Chilonzor',
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=5)).isoformat(),
            **extra,
        }

    def test_booking_without_cover_or_extras_defaults_to_standard(self):
        res = self.client.post('/en/api/v1/user/rentals', self.body(), format='json')

        self.assertEqual(res.status_code, 201)
        rental = Rental.objects.get(pk=res.data['id'])
        self.assertEqual(rental.cover, Rental.Cover.STANDARD)
        self.assertEqual(rental.cover_total, 0)
        self.assertEqual(rental.extras_total, 0)
        self.assertEqual(rental.total_price, 545)

    def test_zero_cover_is_priced_and_stored(self):
        res = self.client.post('/en/api/v1/user/rentals', self.body(cover='zero'), format='json')

        self.assertEqual(res.status_code, 201)
        rental = Rental.objects.get(pk=res.data['id'])
        self.assertEqual(rental.cover_total, 70)
        self.assertEqual(rental.total_price, 621)

    def test_extras_are_attached_and_priced(self):
        res = self.client.post(
            '/en/api/v1/user/rentals',
            self.body(extra_codes=['second_driver', 'child_seat']),
            format='json',
        )

        self.assertEqual(res.status_code, 201)
        rental = Rental.objects.get(pk=res.data['id'])
        self.assertEqual(rental.extras.count(), 2)
        self.assertEqual(rental.extras_total, 55)

    def test_extra_price_is_snapshotted_against_a_later_repricing(self):
        res = self.client.post(
            '/en/api/v1/user/rentals', self.body(extra_codes=['child_seat']), format='json',
        )
        rental = Rental.objects.get(pk=res.data['id'])

        Extra.objects.filter(code='child_seat').update(price_per_day=99)

        self.assertEqual(rental.extras.get().price_per_day, 5)
        self.assertEqual(Rental.objects.get(pk=rental.pk).extras_total, 25)

    def test_client_cannot_name_its_own_total(self):
        res = self.client.post(
            '/en/api/v1/user/rentals', self.body(total_price=1, cover='zero'), format='json',
        )

        self.assertEqual(res.status_code, 201)
        self.assertEqual(Rental.objects.get(pk=res.data['id']).total_price, 621)

    def test_unknown_extra_code_is_rejected(self):
        res = self.client.post(
            '/en/api/v1/user/rentals', self.body(extra_codes=['gold_plating']), format='json',
        )

        self.assertEqual(res.status_code, 400)

    def test_unknown_cover_is_rejected(self):
        res = self.client.post('/en/api/v1/user/rentals', self.body(cover='nonsense'), format='json')

        self.assertEqual(res.status_code, 400)


class QuoteEndpointTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000150')
        cls.renter = make_user('998900000151')
        make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640', daily_price=100)

    def setUp(self):
        self.client.force_authenticate(user=self.renter)

    def body(self, **extra):
        start = timezone.now() + timedelta(days=1)
        return {
            'car': str(self.car.id),
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=5)).isoformat(),
            **extra,
        }

    def test_returns_the_full_breakdown(self):
        res = self.client.post('/en/api/v1/rentals/quote', self.body(cover='zero'), format='json')

        self.assertEqual(res.status_code, 200)
        self.assertEqual(dict(res.data), {
            'days': 5, 'daily_rate': 100, 'base_total': 500,
            'cover_total': 70, 'extras_total': 0,
            'subtotal': 570, 'tax': 51, 'total_price': 621,
        })

    def test_quoting_writes_no_rental(self):
        before = Rental.objects.count()

        self.client.post('/en/api/v1/rentals/quote', self.body(), format='json')

        self.assertEqual(Rental.objects.count(), before)

    def test_quote_matches_what_booking_actually_charges(self):
        quoted = self.client.post('/en/api/v1/rentals/quote', self.body(cover='zero'), format='json')

        booked = self.client.post('/en/api/v1/user/rentals', {
            **self.body(cover='zero'),
            'pick_up_location': 'Chilonzor',
            'drop_of_location': 'Chilonzor',
        }, format='json')

        self.assertEqual(booked.status_code, 201)
        rental = Rental.objects.get(pk=booked.data['id'])
        self.assertEqual(quoted.data['total_price'], rental.total_price)

    def test_reversed_dates_are_a_400(self):
        start = timezone.now() + timedelta(days=5)
        res = self.client.post('/en/api/v1/rentals/quote', {
            'car': str(self.car.id),
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start - timedelta(days=2)).isoformat(),
        }, format='json')

        self.assertEqual(res.status_code, 400)

    def test_unknown_car_is_a_400(self):
        res = self.client.post('/en/api/v1/rentals/quote', self.body(
            car='00000000-0000-0000-0000-000000000000',
        ), format='json')

        self.assertEqual(res.status_code, 400)

    def test_quote_requires_signing_in(self):
        self.client.force_authenticate(user=None)

        res = self.client.post('/en/api/v1/rentals/quote', self.body(), format='json')

        self.assertIn(res.status_code, (401, 403))
