"""What a host can see about their own cars being rented out.

This is the real data the hosting dashboard needs instead of the numbers `lib/owner.js`
invented from a car's id: who booked it, when, and for how much — all of it already stored on
`Rental` since apps.pricing started computing it server-side.
"""

from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.tests.factories import make_car, make_profile, make_rental, make_user

URL = '/en/api/v1/host/rentals'


class HostRentalVisibilityTests(APITestCase):
    def setUp(self):
        self.host = make_user('998900000001')
        self.other_host = make_user('998900000002')
        self.renter_profile = make_profile(make_user('998900000003'))

        self.my_car = make_car(author=self.host)
        self.other_car = make_car(author=self.other_host)

        self.my_rental = make_rental(self.renter_profile, self.my_car, days_from_now=1)
        self.their_rental = make_rental(self.renter_profile, self.other_car, days_from_now=1)

        self.client.force_authenticate(user=self.host)

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_a_host_sees_bookings_for_their_own_cars(self):
        res = self.client.get(URL)

        ids = {row['id'] for row in self.rows(res)}
        self.assertIn(str(self.my_rental.id), ids)

    def test_a_host_does_not_see_bookings_for_someone_elses_car(self):
        res = self.client.get(URL)

        ids = {row['id'] for row in self.rows(res)}
        self.assertNotIn(str(self.their_rental.id), ids)

    def test_the_real_total_price_is_included(self):
        res = self.client.get(URL)

        row = next(r for r in self.rows(res) if r['id'] == str(self.my_rental.id))
        self.assertEqual(row['total_price'], self.my_rental.total_price)
        self.assertGreater(row['total_price'], 0)

    def test_the_renters_name_is_included(self):
        """The renting side's own serializer excludes `user` entirely — a host seeing who
        booked their car is a different, legitimate read the customer-facing endpoints
        never needed."""
        res = self.client.get(URL)

        row = next(r for r in self.rows(res) if r['id'] == str(self.my_rental.id))
        self.assertEqual(row['renter']['first_name'], self.renter_profile.first_name)
        self.assertEqual(row['renter']['last_name'], self.renter_profile.last_name)

    def test_unauthenticated_requests_are_rejected(self):
        self.client.force_authenticate(user=None)

        res = self.client.get(URL)

        self.assertIn(res.status_code, (401, 403))

    def test_a_host_with_no_cars_sees_an_empty_list(self):
        bystander = make_user('998900000009')
        self.client.force_authenticate(user=bystander)

        res = self.client.get(URL)

        self.assertEqual(self.rows(res), [])


class HostRentalCurrentStatusTests(APITestCase):
    """What `lib/owner.js` faked as `status` (on_rent/free) — derivable from real bookings."""

    def setUp(self):
        self.host = make_user('998900000001')
        self.car = make_car(author=self.host)
        self.renter_profile = make_profile(make_user('998900000002'))
        self.client.force_authenticate(user=self.host)

    def test_a_car_mid_rental_shows_up_as_currently_active(self):
        now = timezone.now()
        make_rental(
            self.renter_profile, self.car,
            pick_up_data_time=now - timedelta(hours=2),
            drop_of_data_time=now + timedelta(hours=22),
            days_from_now=0,
        )

        res = self.client.get(URL, {'active': 'true'})

        rows = self.rows(res)
        self.assertEqual(len(rows), 1)

    def test_a_future_booking_is_not_currently_active(self):
        make_rental(self.renter_profile, self.car, days_from_now=10, length_days=3)

        res = self.client.get(URL, {'active': 'true'})

        self.assertEqual(self.rows(res), [])

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data
