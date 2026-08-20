"""A booking's price and its status.

Before these, `Rental` stored neither: the total lived only in the browser, and cancelling a
booking deleted the row, so a cancellation left no trace to reconcile or refund against.
"""

from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.models import Rental
from apps.tests.factories import make_car, make_profile, make_rental, make_user

URL = '/en/api/v1/user/rentals'


class RentalPricingTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = make_user('998900000001')
        cls.profile = make_profile(cls.alice)
        # daily 100, and every bracket 100, so the expected total is easy to state.
        cls.car = make_car(author=make_user('998900000009'), daily_price=100)

    def setUp(self):
        self.client.force_authenticate(user=self.alice)

    def book(self, length_days=5, **extra):
        start = timezone.now() + timedelta(days=1)
        return self.client.post(URL, {
            'car': str(self.car.id),
            'pick_up_location': 'Northgate',
            'drop_of_location': 'Northgate',
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=length_days)).isoformat(),
            'payment_method': 'card',
            **extra,
        }, format='json')

    def test_the_server_stores_the_rate_it_computed(self):
        self.book(length_days=5)

        self.assertEqual(Rental.objects.get().daily_rate, 100)

    def test_the_server_stores_the_total_it_computed(self):
        self.book(length_days=5)

        # 5 days at 100, plus the 9% local tax that arrived with cover and extras.
        rental = Rental.objects.get()
        self.assertEqual(rental.tax, 45)
        self.assertEqual(rental.total_price, 545)

    def test_a_price_sent_by_the_client_is_ignored(self):
        """The whole point: the browser must not be able to name its own price."""
        self.book(length_days=5, total_price=1, daily_rate=1)

        rental = Rental.objects.get()
        self.assertEqual(rental.total_price, 545)
        self.assertEqual(rental.daily_rate, 100)

    def test_the_total_is_returned_to_the_caller(self):
        res = self.book(length_days=5)

        self.assertEqual(res.data['total_price'], 545)


class RentalCancellationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = make_user('998900000001')
        cls.profile = make_profile(cls.alice)
        cls.car = make_car(author=make_user('998900000009'))

    def setUp(self):
        self.client.force_authenticate(user=self.alice)

    def test_a_new_booking_is_confirmed(self):
        rental = make_rental(self.profile, self.car)

        self.assertEqual(rental.status, Rental.Status.CONFIRMED)

    def test_cancelling_keeps_the_row_for_the_record(self):
        rental = make_rental(self.profile, self.car)

        res = self.client.delete(f'{URL}/{rental.id}')

        self.assertEqual(res.status_code, 204)
        self.assertTrue(Rental.objects.filter(pk=rental.pk).exists())

    def test_cancelling_marks_the_booking_cancelled(self):
        rental = make_rental(self.profile, self.car)

        self.client.delete(f'{URL}/{rental.id}')

        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.CANCELLED)

    def test_a_cancelled_booking_leaves_my_trips(self):
        rental = make_rental(self.profile, self.car)
        self.client.delete(f'{URL}/{rental.id}')

        res = self.client.get(URL)

        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        self.assertEqual(rows, [])

    def test_a_cancelled_booking_stays_in_history(self):
        rental = make_rental(self.profile, self.car)
        self.client.delete(f'{URL}/{rental.id}')

        res = self.client.get('/en/api/v1/rentals/history')

        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        self.assertEqual([row['id'] for row in rows], [str(rental.id)])

    def test_cancelling_frees_the_dates_for_someone_else(self):
        rental = make_rental(self.profile, self.car, days_from_now=10, length_days=5)
        self.client.delete(f'{URL}/{rental.id}')

        start = timezone.now() + timedelta(days=11)
        res = self.client.post(URL, {
            'car': str(self.car.id),
            'pick_up_location': 'Northgate',
            'drop_of_location': 'Northgate',
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=2)).isoformat(),
            'payment_method': 'card',
        }, format='json')

        self.assertEqual(res.status_code, 201, res.data)
