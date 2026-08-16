"""The database's own guard against double-booking.

The serializer checks for a clash, but that check is a read followed by a write: two requests
arriving together can both read "free" before either commits. These tests go straight to the
ORM — exactly what a racing request effectively does — so they fail if the constraint is
missing even when the serializer is intact.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.models import Rental
from apps.tests.factories import make_car, make_profile, make_user


class OverlapConstraintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.profile = make_profile(make_user('998900000001'))
        cls.car = make_car(author=make_user('998900000009'))
        cls.start = timezone.now() + timedelta(days=10)

    def create(self, *, offset_days=0, length_days=4, status=Rental.Status.CONFIRMED):
        start = self.start + timedelta(days=offset_days)
        return Rental.objects.create(
            car=self.car,
            user=self.profile,
            pick_up_location='Northgate',
            drop_of_location='Northgate',
            pick_up_data_time=start,
            drop_of_data_time=start + timedelta(days=length_days),
            status=status,
        )

    def test_the_database_refuses_a_second_overlapping_booking(self):
        self.create()

        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            self.create(offset_days=2)

        self.assertIn('rental_no_overlapping_booking', str(caught.exception))

    def test_back_to_back_bookings_are_allowed(self):
        """One customer returns the car at the hour the next collects it — not a clash."""
        self.create(length_days=4)

        self.create(offset_days=4, length_days=3)

        self.assertEqual(Rental.objects.count(), 2)

    def test_a_cancelled_booking_does_not_reserve_its_dates(self):
        self.create(status=Rental.Status.CANCELLED)

        self.create(offset_days=2)

        self.assertEqual(Rental.objects.filter(status=Rental.Status.CONFIRMED).count(), 1)

    def test_the_same_dates_on_a_different_car_are_fine(self):
        self.create()
        other_car = make_car(author=make_user('998900000010'), model='Sportage')

        Rental.objects.create(
            car=other_car,
            user=self.profile,
            pick_up_location='Northgate',
            drop_of_location='Northgate',
            pick_up_data_time=self.start,
            drop_of_data_time=self.start + timedelta(days=4),
        )

        self.assertEqual(Rental.objects.count(), 2)
