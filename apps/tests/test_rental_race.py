"""What the caller sees when the database, not the serializer, catches the clash.

A genuine race cannot be triggered deterministically from a test: it needs two requests to
interleave between `validate()` and `INSERT`. The IntegrityError is therefore injected at the
save boundary — but the assertions are all on the real response the view produces, which is
the thing that must not be a 500.
"""

from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.tests.factories import make_car, make_profile, make_user

URL = '/en/api/v1/user/rentals'


class OverlapRaceResponseTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = make_user('998900000001')
        cls.profile = make_profile(cls.alice)
        cls.car = make_car(author=make_user('998900000009'))

    def setUp(self):
        self.client.force_authenticate(user=self.alice)

    def book(self):
        start = timezone.now() + timedelta(days=5)
        return self.client.post(URL, {
            'car': str(self.car.id),
            'pick_up_location': 'Northgate',
            'drop_of_location': 'Northgate',
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=3)).isoformat(),
            'payment_method': 'card',
        }, format='json')

    def test_a_lost_race_is_reported_as_a_conflict_not_a_crash(self):
        conflict = IntegrityError(
            'duplicate key value violates exclusion constraint "rental_no_overlapping_booking"'
        )

        with patch('apps.views.rentals.RentModelSerializer.save', side_effect=conflict):
            res = self.book()

        self.assertEqual(res.status_code, 409)

    def test_the_conflict_explains_itself(self):
        conflict = IntegrityError('violates exclusion constraint "rental_no_overlapping_booking"')

        with patch('apps.views.rentals.RentModelSerializer.save', side_effect=conflict):
            res = self.book()

        message = str(res.data).lower()
        self.assertIn('booked', message)
        self.assertIn('another slot', message)

    def test_an_unrelated_integrity_error_is_not_disguised_as_a_conflict(self):
        """Only the overlap constraint means "someone beat you to it"; anything else is a bug."""
        unrelated = IntegrityError('null value in column "car_id"')
        with patch('apps.views.rentals.RentModelSerializer.save', side_effect=unrelated):
            with self.assertRaises(IntegrityError):
                self.book()
