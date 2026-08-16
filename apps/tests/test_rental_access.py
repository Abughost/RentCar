"""Who may see and touch a rental.

Every test here is a regression guard for a hole found in the 2026-08-16 audit: the rental
endpoints trusted the URL and never asked whether the caller owned the row.
"""

from rest_framework.test import APITestCase

from apps.models import Rental
from apps.tests.factories import make_car, make_profile, make_rental, make_user


class RentalAccessTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = make_user('998900000001')
        cls.bob = make_user('998900000002')
        cls.alice_profile = make_profile(cls.alice)
        cls.bob_profile = make_profile(cls.bob)

        cls.car = make_car(author=cls.alice)
        cls.alice_rental = make_rental(cls.alice_profile, cls.car, days_from_now=1)
        cls.bob_rental = make_rental(cls.bob_profile, cls.car, days_from_now=30)

    def setUp(self):
        self.client.force_authenticate(user=self.alice)

    def test_history_lists_only_the_callers_own_rentals(self):
        res = self.client.get('/en/api/v1/rentals/history')

        self.assertEqual(res.status_code, 200)
        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        returned = {str(row['id']) for row in rows}
        self.assertEqual(returned, {str(self.alice_rental.id)})

    def test_cannot_read_another_users_rental(self):
        res = self.client.get(f'/en/api/v1/user/rentals/{self.bob_rental.id}')

        self.assertEqual(res.status_code, 404)

    def test_cannot_cancel_another_users_rental(self):
        res = self.client.delete(f'/en/api/v1/user/rentals/{self.bob_rental.id}')

        self.assertEqual(res.status_code, 404)
        self.bob_rental.refresh_from_db()
        self.assertEqual(self.bob_rental.status, Rental.Status.CONFIRMED)

    def test_can_read_own_rental(self):
        res = self.client.get(f'/en/api/v1/user/rentals/{self.alice_rental.id}')

        self.assertEqual(res.status_code, 200)

    def test_can_cancel_own_rental(self):
        # Cancelling is a status change, not a delete — see test_rental_lifecycle for why.
        res = self.client.delete(f'/en/api/v1/user/rentals/{self.alice_rental.id}')

        self.assertEqual(res.status_code, 204)
        self.alice_rental.refresh_from_db()
        self.assertEqual(self.alice_rental.status, Rental.Status.CANCELLED)
