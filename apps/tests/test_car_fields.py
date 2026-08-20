"""The columns every car card in the mobile design shows, and who may read the plate."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.models import Car
from apps.tests.factories import make_car, make_profile, make_rental, make_user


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
