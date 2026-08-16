"""A car's rating — real, from the `Reviews` model, which had no API reading it at all.

The hosting dashboard used to hash a number in [4.5, 5.0) out of the car's id. This is what
replaces it: an honest average, and `None` — not a fabricated 4.7 — when nobody has reviewed
the car yet.
"""

from rest_framework.test import APITestCase

from apps.models.cars import Reviews
from apps.tests.factories import make_car, make_user

URL = '/en/api/v1/cars'


class CarRatingTests(APITestCase):
    def setUp(self):
        self.car = make_car(author=make_user('998900000009'))

    def test_a_car_with_no_reviews_has_no_rating(self):
        res = self.client.get(f'{URL}/{self.car.id}')

        self.assertIsNone(res.data['rating'])

    def test_a_car_with_one_review_shows_that_score(self):
        reviewer = make_user('998900000001')
        Reviews.objects.create(car=self.car, user=reviewer, stars=4, comment='Good car.')

        res = self.client.get(f'{URL}/{self.car.id}')

        self.assertEqual(res.data['rating'], 4.0)

    def test_several_reviews_average_together(self):
        for i, stars in enumerate((5, 3, 4)):
            reviewer = make_user(f'99890000000{i}')
            Reviews.objects.create(car=self.car, user=reviewer, stars=stars, comment='x')

        res = self.client.get(f'{URL}/{self.car.id}')

        self.assertEqual(res.data['rating'], 4.0)

    def test_the_list_endpoint_carries_the_same_rating(self):
        reviewer = make_user('998900000001')
        Reviews.objects.create(car=self.car, user=reviewer, stars=5, comment='x')

        res = self.client.get(URL, {'page_size': 10})

        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        row = next(r for r in rows if r['id'] == str(self.car.id))
        self.assertEqual(row['rating'], 5.0)
