"""Where a car is, and finding the ones near you."""

from decimal import Decimal

from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from apps.geo import bounding_box, haversine_km, parse_near
from apps.models import Car
from apps.tests.factories import make_car, make_user


class HaversineTests(SimpleTestCase):
    def test_distance_between_a_point_and_itself_is_zero(self):
        self.assertEqual(haversine_km(41.31, 69.24, 41.31, 69.24), 0.0)

    def test_one_degree_of_latitude_is_about_111_km(self):
        self.assertAlmostEqual(haversine_km(41.0, 69.0, 42.0, 69.0), 111.19, places=1)

    def test_known_tashkent_hop(self):
        # Chilonzor to Yunusobod, roughly 10 km apart.
        km = haversine_km(41.2756, 69.2034, 41.3494, 69.2894)
        self.assertGreater(km, 7)
        self.assertLess(km, 12)


class BoundingBoxTests(SimpleTestCase):
    def test_box_is_square_in_degrees_at_the_equator(self):
        min_lat, max_lat, min_lon, max_lon = bounding_box(0.0, 0.0, 110.574)

        self.assertAlmostEqual(max_lat - min_lat, 2.0, places=1)
        self.assertAlmostEqual(max_lon - min_lon, 2.0, places=1)

    def test_longitude_span_grows_at_higher_latitude(self):
        _, _, min_lon, max_lon = bounding_box(60.0, 0.0, 110.574)

        # cos(60°) = 0.5, so a degree of longitude is half as wide and the box spans twice as many.
        self.assertAlmostEqual(max_lon - min_lon, 4.0, places=1)

    def test_does_not_divide_by_zero_at_the_pole(self):
        _, _, min_lon, max_lon = bounding_box(90.0, 0.0, 5.0)

        self.assertEqual((min_lon, max_lon), (-180.0, 180.0))


class ParseNearTests(SimpleTestCase):
    def test_parses_a_comma_pair(self):
        self.assertEqual(parse_near('41.311081,69.240562'), (41.311081, 69.240562))

    def test_rejects_a_single_number(self):
        with self.assertRaises(ValueError):
            parse_near('41.311081')

    def test_rejects_text(self):
        with self.assertRaises(ValueError):
            parse_near('here,there')

    def test_rejects_out_of_range_latitude(self):
        with self.assertRaises(ValueError):
            parse_near('91.0,69.0')

    def test_rejects_out_of_range_longitude(self):
        with self.assertRaises(ValueError):
            parse_near('41.0,181.0')

    def test_rejects_an_empty_value(self):
        with self.assertRaises(ValueError):
            parse_near('')


class CarLocationTests(APITestCase):
    def test_host_can_store_coordinates(self):
        car = make_car(
            author=make_user('998900000120'), plate='12 B 640',
            latitude=Decimal('41.311081'), longitude=Decimal('69.240562'),
        )

        stored = Car.objects.get(pk=car.pk)
        self.assertEqual(stored.latitude, Decimal('41.311081'))
        self.assertEqual(stored.longitude, Decimal('69.240562'))

    def test_coordinates_are_optional(self):
        car = make_car(author=make_user('998900000121'), plate='45 K 217')

        self.assertIsNone(Car.objects.get(pk=car.pk).latitude)


class ProximitySearchTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        owner = make_user('998900000130')
        # Chilonzor, the search origin.
        cls.near_car = make_car(
            author=owner, plate='01 A 001', model='Spark',
            latitude=Decimal('41.275600'), longitude=Decimal('69.203400'),
        )
        # ~1.4 km north — inside a 2 km circle.
        cls.mid_car = make_car(
            author=owner, plate='01 A 002', model='Cobalt',
            latitude=Decimal('41.288000'), longitude=Decimal('69.203400'),
        )
        # Yunusobod, ~10 km away — outside.
        cls.far_car = make_car(
            author=owner, plate='01 A 003', model='Sonata',
            latitude=Decimal('41.349400'), longitude=Decimal('69.289400'),
        )
        cls.unplaced_car = make_car(author=owner, plate='01 A 004', model='Damas')

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_returns_only_cars_inside_the_radius(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=2')

        self.assertEqual(res.status_code, 200)
        self.assertEqual({row['model'] for row in self.rows(res)}, {'Spark', 'Cobalt'})

    def test_results_are_sorted_nearest_first(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=2')

        self.assertEqual([row['model'] for row in self.rows(res)], ['Spark', 'Cobalt'])

    def test_each_row_carries_its_distance(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=2')

        self.assertEqual(self.rows(res)[0]['distance_km'], 0.0)

    def test_a_corner_of_the_bounding_box_is_excluded_by_the_circle(self):
        # A point 1.9 km north-east of the origin sits inside a 2 km square but outside the
        # 2 km circle: sqrt(1.9^2 + 1.9^2) = 2.7 km.
        make_car(
            author=make_user('998900000131'), plate='01 A 005', model='Corner',
            latitude=Decimal('41.292782'), longitude=Decimal('69.226114'),
        )

        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=2')

        self.assertNotIn('Corner', {row['model'] for row in self.rows(res)})

    def test_distance_is_absent_without_a_near_parameter(self):
        res = self.client.get('/en/api/v1/cars')

        self.assertNotIn('distance_km', self.rows(res)[0])

    def test_car_without_coordinates_still_appears_in_a_plain_listing(self):
        res = self.client.get('/en/api/v1/cars')

        self.assertIn('Damas', {row['model'] for row in self.rows(res)})

    def test_car_without_coordinates_is_absent_from_a_proximity_search(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=50')

        self.assertNotIn('Damas', {row['model'] for row in self.rows(res)})

    def test_malformed_near_is_a_400_not_a_500(self):
        res = self.client.get('/en/api/v1/cars?near=here')

        self.assertEqual(res.status_code, 400)

    def test_out_of_range_latitude_is_a_400(self):
        res = self.client.get('/en/api/v1/cars?near=91,69')

        self.assertEqual(res.status_code, 400)

    def test_malformed_radius_is_a_400(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=soon')

        self.assertEqual(res.status_code, 400)

    def test_absurd_radius_is_a_400(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=99999')

        self.assertEqual(res.status_code, 400)
