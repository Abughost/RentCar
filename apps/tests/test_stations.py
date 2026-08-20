"""Named handover points — the "Pick up near" picker."""

from decimal import Decimal

from rest_framework.test import APITestCase

from apps.models import Station


class StationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.chilonzor = Station.objects.create(
            name='Chilonzor · Bunyodkor', city='Tashkent',
            latitude=Decimal('41.275600'), longitude=Decimal('69.203400'),
        )
        cls.airport = Station.objects.create(
            name='Airport · Terminal 2', city='Tashkent',
            latitude=Decimal('41.257900'), longitude=Decimal('69.281200'),
        )
        cls.samarkand = Station.objects.create(
            name='Registon', city='Samarkand',
            latitude=Decimal('39.654700'), longitude=Decimal('66.975800'),
        )
        cls.closed = Station.objects.create(
            name='Old depot', city='Tashkent', is_active=False,
            latitude=Decimal('41.300000'), longitude=Decimal('69.300000'),
        )

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_lists_active_stations_without_signing_in(self):
        res = self.client.get('/en/api/v1/stations')

        self.assertEqual(res.status_code, 200)
        names = {row['name'] for row in self.rows(res)}
        self.assertEqual(names, {'Chilonzor · Bunyodkor', 'Airport · Terminal 2', 'Registon'})

    def test_inactive_station_is_hidden(self):
        res = self.client.get('/en/api/v1/stations')

        self.assertNotIn('Old depot', {row['name'] for row in self.rows(res)})

    def test_filters_by_city(self):
        res = self.client.get('/en/api/v1/stations?city=Tashkent')

        names = {row['name'] for row in self.rows(res)}
        self.assertEqual(names, {'Chilonzor · Bunyodkor', 'Airport · Terminal 2'})

    def test_city_filter_is_case_insensitive(self):
        res = self.client.get('/en/api/v1/stations?city=tashkent')

        self.assertEqual(len(self.rows(res)), 2)

    def test_row_carries_coordinates(self):
        res = self.client.get('/en/api/v1/stations?city=Samarkand')

        row = self.rows(res)[0]
        self.assertEqual(row['latitude'], '39.654700')
        self.assertEqual(row['longitude'], '66.975800')
