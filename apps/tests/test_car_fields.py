"""The columns every car card in the mobile design shows, and who may read the plate."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APITestCase

from apps.models import Car, CarBrand, CarCategory
from apps.models.cars import CarColor
from apps.tests.factories import make_car, make_profile, make_rental, make_user
from apps.utils import normalize_plate


class CarFieldTests(TestCase):
    def test_car_stores_plate_and_seats(self):
        car = make_car(author=make_user('998900000101'), plate='12 B 640', seats=5)

        stored = Car.objects.get(pk=car.pk)
        self.assertEqual(stored.plate, '12 B 640')
        self.assertEqual(stored.seats, 5)

    def test_seats_defaults_to_five(self):
        car = make_car(author=make_user('998900000102'), plate='45 K 217')

        self.assertEqual(Car.objects.get(pk=car.pk).seats, 5)


class PlateVisibilityTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000110')
        cls.renter = make_user('998900000111')
        cls.renter_profile = make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def url(self):
        return f'/en/api/v1/cars/{self.car.id}'

    def test_anonymous_reader_never_sees_the_plate(self):
        res = self.client.get(self.url())

        self.assertEqual(res.status_code, 200)
        self.assertNotIn('plate', res.data)

    def test_owner_always_sees_the_plate(self):
        self.client.force_authenticate(user=self.owner)

        res = self.client.get(self.url())

        self.assertEqual(res.data['plate'], '12 B 640')

    def test_renter_two_days_out_does_not_see_the_plate(self):
        make_rental(
            self.renter_profile, self.car,
            pick_up_data_time=timezone.now() + timedelta(days=2),
            drop_of_data_time=timezone.now() + timedelta(days=4),
        )
        self.client.force_authenticate(user=self.renter)

        res = self.client.get(self.url())

        self.assertNotIn('plate', res.data)

    def test_renter_thirty_minutes_out_sees_the_plate(self):
        make_rental(
            self.renter_profile, self.car,
            pick_up_data_time=timezone.now() + timedelta(minutes=30),
            drop_of_data_time=timezone.now() + timedelta(days=2),
        )
        self.client.force_authenticate(user=self.renter)

        res = self.client.get(self.url())

        self.assertEqual(res.data['plate'], '12 B 640')

    def test_cancelled_rental_does_not_reveal_the_plate(self):
        rental = make_rental(
            self.renter_profile, self.car,
            pick_up_data_time=timezone.now() + timedelta(minutes=30),
            drop_of_data_time=timezone.now() + timedelta(days=2),
        )
        rental.status = 'cancelled'
        rental.save(update_fields=['status'])
        self.client.force_authenticate(user=self.renter)

        res = self.client.get(self.url())

        self.assertNotIn('plate', res.data)


class NormalizePlateTests(TestCase):
    """Uzbekistan's post-2009 format: 2-digit region, letter, 3-digit serial, 2-letter suffix."""

    def test_accepts_the_canonical_shape(self):
        self.assertEqual(normalize_plate('01 A 123 BC'), '01 A 123 BC')

    def test_normalises_loose_spacing_and_case(self):
        self.assertEqual(normalize_plate('01a123bc'), '01 A 123 BC')

    def test_rejects_a_plate_missing_the_suffix_letters(self):
        with self.assertRaises(ValidationError):
            normalize_plate('01 A 123')

    def test_rejects_a_disallowed_letter(self):
        # 'O' is skipped on real plates — it reads as a zero.
        with self.assertRaises(ValidationError):
            normalize_plate('01 O 123 BC')


class CarWritePlateValidationTests(APITestCase):
    """The write path (POST /cars) normalises and validates `plate`; the read model does not."""

    URL = '/en/api/v1/cars'

    def setUp(self):
        self.host = make_user('998900000112')
        make_profile(self.host)
        self.client.force_authenticate(user=self.host)

    def payload(self, **overrides):
        brand = CarBrand.objects.first() or CarBrand.objects.create(name='Kia')
        category = CarCategory.objects.first() or CarCategory.objects.create(name='Sedan')
        colour = CarColor.objects.first() or CarColor.objects.create(name='Black')
        payload = {
            'model': 'Sportage',
            'brand': str(brand.id),
            'category': str(category.id),
            'color': str(colour.id),
            'year': '2021-01-01',
            'deposit': 900,
            'limit_km': 250,
            'fuel_type': 'gas',
            'transmission_type': 'automatic',
            'daily_price': 90,
        }
        payload.update(overrides)
        return payload

    def test_a_loosely_formatted_plate_is_stored_canonically(self):
        res = self.client.post(self.URL, self.payload(plate='01a123bc'), format='json')

        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Car.objects.get(pk=res.data['id']).plate, '01 A 123 BC')

    def test_a_malformed_plate_is_rejected(self):
        res = self.client.post(self.URL, self.payload(plate='ABC123'), format='json')

        self.assertEqual(res.status_code, 400)
        self.assertIn('plate', res.data)

    def test_a_listing_without_a_plate_still_succeeds(self):
        res = self.client.post(self.URL, self.payload(), format='json')

        self.assertEqual(res.status_code, 201, res.data)
