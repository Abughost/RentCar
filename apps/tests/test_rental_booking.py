"""What the API must refuse to book.

Before the 2026-08-16 audit fixes the serializer had no `validate()` at all: a rental in the
past, one that ended before it started, a second booking over the top of an existing one and
a car flagged unavailable were all answered 201.
"""

from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.models import Rental
from apps.tests.factories import make_car, make_profile, make_rental, make_user

URL = '/en/api/v1/user/rentals'


class RentalBookingValidationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = make_user('998900000001')
        cls.alice_profile = make_profile(cls.alice)
        cls.owner = make_user('998900000009')
        cls.car = make_car(author=cls.owner)

    def setUp(self):
        self.client.force_authenticate(user=self.alice)

    def book(self, *, start_in_days=1, length_days=3, car=None):
        start = timezone.now() + timedelta(days=start_in_days)
        return self.client.post(URL, {
            'car': str((car or self.car).id),
            'pick_up_location': 'Northgate',
            'drop_of_location': 'Northgate',
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=length_days)).isoformat(),
            'payment_method': 'card',
        }, format='json')

    def test_accepts_a_plain_future_booking(self):
        res = self.book()

        self.assertEqual(res.status_code, 201, res.data)

    def test_rejects_return_before_pick_up(self):
        res = self.book(length_days=-2)

        self.assertEqual(res.status_code, 400)
        self.assertEqual(Rental.objects.count(), 0)

    def test_rejects_pick_up_in_the_past(self):
        res = self.book(start_in_days=-5)

        self.assertEqual(res.status_code, 400)
        self.assertEqual(Rental.objects.count(), 0)

    def test_rejects_a_car_that_is_not_available(self):
        parked = make_car(author=self.owner, is_available=False)

        res = self.book(car=parked)

        self.assertEqual(res.status_code, 400)
        self.assertEqual(Rental.objects.count(), 0)

    def test_rejects_a_booking_overlapping_an_existing_one(self):
        make_rental(self.alice_profile, self.car, days_from_now=10, length_days=5)

        # Starts inside the run of the booking above.
        res = self.book(start_in_days=12, length_days=3)

        self.assertEqual(res.status_code, 400)
        self.assertEqual(Rental.objects.count(), 1)

    def test_allows_a_booking_that_starts_after_the_previous_one_ends(self):
        make_rental(self.alice_profile, self.car, days_from_now=10, length_days=5)

        res = self.book(start_in_days=20, length_days=3)

        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Rental.objects.count(), 2)
