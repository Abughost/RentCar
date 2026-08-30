"""P2P: a member lists, edits and removes their own car. Nobody else's.

Before this, `CarModelViewSet.permission_classes = [IsAdminOrReadOnly]` meant only staff could
write at all — the "List your car" flow the front end offers had no endpoint to actually reach,
and stored the listing in localStorage instead of on the server.
"""

from rest_framework.test import APITestCase

from apps.models import Car, CarBrand, CarCategory
from apps.models.cars import CarColor
from apps.tests.factories import make_car, make_profile, make_user

URL = '/en/api/v1/cars'


def car_payload(**overrides):
    brand = CarBrand.objects.first() or CarBrand.objects.create(name='Kia')
    category = CarCategory.objects.first() or CarCategory.objects.create(name='Sedan')
    colour = CarColor.objects.first() or CarColor.objects.create(name='Black')
    payload = {
        'model': 'Sportage',
        'brand': str(brand.id),
        'category': str(category.id),
        'color': str(colour.id),
        'year': '2021-01-01',
        'deposit': 900,
        'limit_km': 250,
        'fuel_type': 'gas',
        'transmission_type': 'automatic',
        'daily_price': 90,
        'one_to_three_day': 90,
        'three_to_seven_day': 80,
        'seven_to_thirty_day': 70,
        'over_thirty_day': 60,
    }
    payload.update(overrides)
    return payload


class CarCreationTests(APITestCase):
    def setUp(self):
        self.host = make_user('998900000001')
        make_profile(self.host)  # is_registered — hosting requires a verified account too.
        self.client.force_authenticate(user=self.host)

    def test_a_registered_member_can_list_their_own_car(self):
        res = self.client.post(URL, car_payload(), format='json')

        self.assertEqual(res.status_code, 201, res.data)

    def test_the_listing_is_attributed_to_the_caller_not_the_request_body(self):
        other = make_user('998900000002')

        res = self.client.post(URL, car_payload(author=str(other.id)), format='json')

        car = Car.objects.get(id=res.data['id'])
        self.assertEqual(car.author, self.host)

    def test_it_stores_a_real_price_row_not_just_the_headline_figure(self):
        res = self.client.post(URL, car_payload(daily_price=90, three_to_seven_day=80), format='json')

        car = Car.objects.get(id=res.data['id'])
        self.assertEqual(car.price.daily_price, 90)
        self.assertEqual(car.price.three_to_seven_day, 80)

    def test_a_blank_bracket_defaults_to_the_recommended_discounted_price(self):
        from apps.pricing import recommended_tier_price

        payload = car_payload(daily_price=200)
        payload.pop('over_thirty_day')

        res = self.client.post(URL, payload, format='json')

        car = Car.objects.get(id=res.data['id'])
        self.assertEqual(car.price.over_thirty_day, recommended_tier_price(200, 'over_thirty_day'))

    def test_an_unregistered_account_cannot_list_a_car(self):
        guest = make_user('998900000003')  # no UserProfile — never finished sign-up
        self.client.force_authenticate(user=guest)

        res = self.client.post(URL, car_payload(), format='json')

        self.assertEqual(res.status_code, 403)

    def test_an_anonymous_visitor_cannot_list_a_car(self):
        self.client.force_authenticate(user=None)

        res = self.client.post(URL, car_payload(), format='json')

        self.assertIn(res.status_code, (401, 403))


class CarCreationDefaultsTests(APITestCase):
    """DRF's `BooleanField` special-cases HTML form input: when the multipart body it came
    from is missing a boolean key entirely, DRF reads that the same way a browser reads an
    unchecked checkbox — as `False` — rather than "not provided, use the model default". The
    listing form never sends `is_available` on create, so every new car was born paused."""

    def test_a_new_listing_is_available_by_default_even_over_multipart(self):
        host = make_user('998900000001')
        make_profile(host)
        self.client.force_authenticate(user=host)

        payload = car_payload()
        payload.pop('is_available', None)

        res = self.client.post(URL, payload, format='multipart')

        self.assertEqual(res.status_code, 201, res.data)
        car = Car.objects.get(id=res.data['id'])
        self.assertTrue(car.is_available)


class CarOwnershipEditingTests(APITestCase):
    def setUp(self):
        self.owner = make_user('998900000001')
        make_profile(self.owner)
        self.stranger = make_user('998900000002')
        make_profile(self.stranger)
        self.car = make_car(author=self.owner)

    def test_the_owner_can_update_their_own_car(self):
        self.client.force_authenticate(user=self.owner)

        res = self.client.patch(f'{URL}/{self.car.id}', {'model': 'Sportage EX'}, format='json')

        self.assertEqual(res.status_code, 200, res.data)
        self.car.refresh_from_db()
        self.assertEqual(self.car.model, 'Sportage EX')

    def test_the_owner_can_pause_their_own_car(self):
        self.client.force_authenticate(user=self.owner)

        res = self.client.patch(f'{URL}/{self.car.id}', {'is_available': False}, format='json')

        self.assertEqual(res.status_code, 200, res.data)
        self.car.refresh_from_db()
        self.assertFalse(self.car.is_available)

    def test_a_stranger_cannot_update_someone_elses_car(self):
        self.client.force_authenticate(user=self.stranger)

        res = self.client.patch(f'{URL}/{self.car.id}', {'model': 'Hijacked'}, format='json')

        self.assertEqual(res.status_code, 403)
        self.car.refresh_from_db()
        self.assertNotEqual(self.car.model, 'Hijacked')

    def test_a_stranger_cannot_delete_someone_elses_car(self):
        self.client.force_authenticate(user=self.stranger)

        res = self.client.delete(f'{URL}/{self.car.id}')

        self.assertEqual(res.status_code, 403)
        self.assertTrue(Car.objects.filter(pk=self.car.pk).exists())

    def test_staff_can_still_moderate_any_car(self):
        staff = make_user('998900000009', role='admin', is_staff=True)
        self.client.force_authenticate(user=staff)

        res = self.client.patch(f'{URL}/{self.car.id}', {'is_available': False}, format='json')

        self.assertEqual(res.status_code, 200, res.data)


class MyCarsFilterTests(APITestCase):
    def setUp(self):
        self.alice = make_user('998900000001')
        self.bob = make_user('998900000002')
        self.alice_car = make_car(author=self.alice, is_available=True)
        self.alice_paused_car = make_car(author=self.alice, is_available=False, model='Paused')
        self.bob_car = make_car(author=self.bob)
        self.client.force_authenticate(user=self.alice)

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_mine_returns_only_the_callers_cars(self):
        res = self.client.get(URL, {'mine': 'true'})

        ids = {row['id'] for row in self.rows(res)}
        self.assertEqual(ids, {str(self.alice_car.id), str(self.alice_paused_car.id)})

    def test_mine_includes_paused_cars_the_public_listing_hides(self):
        res = self.client.get(URL, {'mine': 'true'})

        ids = {row['id'] for row in self.rows(res)}
        self.assertIn(str(self.alice_paused_car.id), ids)

    def test_the_public_listing_still_hides_paused_cars(self):
        res = self.client.get(URL)

        ids = {row['id'] for row in self.rows(res)}
        self.assertNotIn(str(self.alice_paused_car.id), ids)

    def test_mine_without_authentication_is_rejected(self):
        self.client.force_authenticate(user=None)

        res = self.client.get(URL, {'mine': 'true'})

        self.assertIn(res.status_code, (401, 403))


class CarListAvailabilityFieldTests(APITestCase):
    """`is_available` has to round-trip through the list serializer, or the front end has no
    way to tell a paused car from a live one — every car reads as paused when the field is
    simply absent from the response, which is worse than wrong: it is silently wrong."""

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_the_list_response_reports_availability(self):
        host = make_user('998900000001')
        make_car(author=host, is_available=True)
        self.client.force_authenticate(user=host)

        res = self.client.get(URL, {'mine': 'true'})

        row = self.rows(res)[0]
        self.assertIn('is_available', row)
        self.assertTrue(row['is_available'])
