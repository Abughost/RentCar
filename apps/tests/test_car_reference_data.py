"""Reference data a host picks from when listing a car.

Brand and category already had list endpoints; colour did not — the front end had nowhere
real to fetch options from, which is exactly the kind of gap that gets papered over with a
hard-coded list instead.
"""

from rest_framework.test import APITestCase

from apps.models.cars import CarColor

URL = '/en/api/v1/cars/color'


class CarColorListTests(APITestCase):
    def test_colours_are_listed_without_authentication(self):
        CarColor.objects.create(name='White')
        CarColor.objects.create(name='Black')

        res = self.client.get(URL)

        self.assertEqual(res.status_code, 200)
        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        self.assertEqual({row['name'] for row in rows}, {'White', 'Black'})
