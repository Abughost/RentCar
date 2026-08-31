"""The public car list: search, filtering, and the query budget behind them."""

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from apps.models import CarBrand
from apps.tests.factories import make_car, make_user

URL = '/en/api/v1/cars'


class CarSearchTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000009')
        toyota = CarBrand.objects.create(name='Toyota')
        kia = CarBrand.objects.create(name='Kia')

        cls.camry = make_car(author=cls.owner, model='Camry')
        cls.camry.brand = toyota
        cls.camry.save(update_fields=['brand'])

        cls.sportage = make_car(author=cls.owner, model='Sportage')
        cls.sportage.brand = kia
        cls.sportage.save(update_fields=['brand'])

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_search_by_brand_name_does_not_error(self):
        res = self.client.get(URL, {'search': 'Toyota'})

        self.assertEqual(res.status_code, 200)

    def test_search_by_brand_name_returns_only_that_brand(self):
        res = self.client.get(URL, {'search': 'Toyota'})

        models = [row['model'] for row in self.rows(res)]
        self.assertEqual(models, ['Camry'])

    def test_search_by_car_model(self):
        res = self.client.get(URL, {'search': 'Sportage'})

        models = [row['model'] for row in self.rows(res)]
        self.assertEqual(models, ['Sportage'])


class CarListQueryBudgetTests(APITestCase):
    """The list serializer used to fire one CarPrice query and one feature query per row."""

    @classmethod
    def setUpTestData(cls):
        owner = make_user('998900000009')
        for i in range(10):
            make_car(author=owner, model=f'Car {i}')

    def count_queries_for(self, page_size):
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(URL, {'page_size': page_size})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(len(self.rows(res)), page_size)
        return len(ctx)

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_query_count_does_not_grow_with_the_number_of_cars(self):
        """The N+1 this guards against cost 21 queries for 10 cars and 11 for 5."""
        self.assertEqual(self.count_queries_for(10), self.count_queries_for(5))

    def test_listing_stays_within_a_flat_query_budget(self):
        # cars page (brand + price joined via select_related) + prefetched features + images.
        self.assertEqual(self.count_queries_for(10), 3)
