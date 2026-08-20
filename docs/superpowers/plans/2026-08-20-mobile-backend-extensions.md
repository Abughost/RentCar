# Mobile Backend Extensions — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the four gaps between the KM0 mobile design and this API — messaging, car geo + stations, damage cover and extras, and the missing `plate`/`seats` columns — so the Expo app never has to invent a number to fill a screen.

**Architecture:** Four independent slices onto the existing Django/DRF app. New models go in `apps/models/`, one module per concern, exported through `apps/models/__init__.py`. Serializers, views and tests follow the same one-module-per-concern split already in place. Pricing stays server-authoritative: `apps/pricing.py` grows cover, extras and tax, and the client never names a price.

**Tech Stack:** Django 5.2, DRF, SimpleJWT, django-filter, drf-spectacular, PostgreSQL (with `btree_gist`, no PostGIS), Django's own test runner.

**Spec:** `docs/superpowers/specs/2026-08-20-mobile-backend-extensions-design.md`

## Global Constraints

- **The existing 78 tests must stay green.** A red one means a compatibility break, not a test to update.
- Run the suite with `.venv/bin/python manage.py test apps.tests --noinput`. This project uses Django's runner, **not pytest**.
- Lint gate is `make check` → `flake8 .`, `isort --check-only .`, then the suite. Line length 120.
- Test object builders are hand-rolled in `apps/tests/factories.py`. **Do not add factory_boy** or any other test dependency.
- API paths carry a language prefix: `/en/api/v1/<path>`. Routes have `trailing_slash=False`.
- All money is stored in whole units as `PositiveIntegerField`, matching `daily_rate` and `total_price`.
- Rounding money is `ROUND_HALF_UP` on a `Decimal`, never Python's banker's rounding.
- Unauthorised access to someone else's row answers **404, not 403** — a 403 confirms the row exists.
- New model classes must be added to `apps/models/__init__.py` (`__all__` included), serializers to `apps/serializers/__init__.py`, views to `apps/views/__init__.py`.
- No websockets, no Channels, no PostGIS, no geocoding service, no telematics.

---

## File Structure

| File | Responsibility |
|---|---|
| `apps/models/stations.py` | `Station` — named handover points |
| `apps/models/messaging.py` | `Thread`, `Message` |
| `apps/models/extras.py` | `Extra`, `RentalExtra` |
| `apps/models/cars.py` (modify) | `plate`, `seats`, `latitude`, `longitude` on `Car` |
| `apps/models/rentals.py` (modify) | `Cover` choices, `cover`, `cover_total`, `extras_total`, `tax` |
| `apps/geo.py` | haversine + bounding box, pure functions, no Django imports |
| `apps/pricing.py` (modify) | cover rates, extras, tax, extended `Quote` |
| `apps/stats.py` | owner trust statistics (trips hosted, response rate, response time) |
| `apps/serializers/stations.py` | `StationModelSerializer` |
| `apps/serializers/messaging.py` | `ThreadModelSerializer`, `MessageModelSerializer` |
| `apps/serializers/extras.py` | `ExtraModelSerializer` |
| `apps/views/stations.py` | `StationListAPIView` |
| `apps/views/messaging.py` | thread + message endpoints |
| `apps/views/rentals.py` (modify) | `RentalQuoteAPIView` |
| `apps/tests/test_car_fields.py` | plate/seats columns and the plate visibility rule |
| `apps/tests/test_geo.py` | haversine, bounding box, proximity search |
| `apps/tests/test_stations.py` | station endpoint |
| `apps/tests/test_pricing_extras.py` | cover, extras, tax, quote endpoint |
| `apps/tests/test_messaging.py` | threads, messages, permissions |
| `apps/tests/test_owner_stats.py` | trust statistics |

---

### Task 1: `Car.plate` and `Car.seats`

**Files:**
- Modify: `apps/models/cars.py` (class `Car`)
- Create: `apps/migrations/00XX_car_plate_seats.py` (generated, then hand-edited for backfill)
- Test: `apps/tests/test_car_fields.py`

**Interfaces:**
- Produces: `Car.plate` (`CharField(max_length=20)`), `Car.seats` (`PositiveSmallIntegerField(default=5)`). Later tasks read `car.plate`.

- [ ] **Step 1: Write the failing test**

```python
"""The columns every car card in the mobile design shows."""

from django.test import TestCase

from apps.models import Car
from apps.tests.factories import make_car, make_user


class CarFieldTests(TestCase):
    def test_car_stores_plate_and_seats(self):
        car = make_car(author=make_user('998900000101'), plate='12 B 640', seats=5)

        stored = Car.objects.get(pk=car.pk)
        self.assertEqual(stored.plate, '12 B 640')
        self.assertEqual(stored.seats, 5)

    def test_seats_defaults_to_five(self):
        car = make_car(author=make_user('998900000102'), plate='45 K 217')

        self.assertEqual(Car.objects.get(pk=car.pk).seats, 5)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_car_fields -v 2`
Expected: FAIL — `TypeError: Car() got unexpected keyword arguments: 'plate', 'seats'`

- [ ] **Step 3: Add the fields**

In `apps/models/cars.py`, inside `class Car`, after `limit_km`:

```python
    plate = CharField(max_length=20, default='UNSET')
    seats = PositiveSmallIntegerField(default=5)
```

Add `PositiveSmallIntegerField` to the `django.db.models` import list at the top of the file.

- [ ] **Step 4: Generate the migration**

Run: `.venv/bin/python manage.py makemigrations apps`
Expected: a new migration adding both columns. Existing rows take `'UNSET'` and `5`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS — 80 tests, none red.

- [ ] **Step 6: Commit**

```bash
git add apps/models/cars.py apps/migrations apps/tests/test_car_fields.py
git commit -m "feat: add plate and seats to Car"
```

---

### Task 2: Plate visibility rule

**Files:**
- Modify: `apps/serializers/cars.py` (`CarModelSerializer`, `CarDetailModelSerializer`)
- Test: `apps/tests/test_car_fields.py`

**Interfaces:**
- Consumes: `Car.plate` from Task 1.
- Produces: `apps.serializers.cars.plate_visible_to(car, user) -> bool`.

The design's confirmation copy reads *"The plate appears an hour before handover."* The serializer omits `plate` entirely — not blank, not masked, **absent** — unless the reader owns the car or holds a non-cancelled rental starting within the next hour or already under way.

- [ ] **Step 1: Write the failing test**

```python
from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.tests.factories import make_car, make_profile, make_rental, make_user


class PlateVisibilityTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000110')
        cls.renter = make_user('998900000111')
        cls.stranger = make_user('998900000112')
        cls.renter_profile = make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def url(self):
        return f'/en/api/v1/cars/{self.car.id}'

    def test_anonymous_reader_never_sees_the_plate(self):
        res = self.client.get(self.url())

        self.assertEqual(res.status_code, 200)
        self.assertNotIn('plate', res.data)

    def test_owner_always_sees_the_plate(self):
        self.client.force_authenticate(user=self.owner)

        res = self.client.get(self.url())

        self.assertEqual(res.data['plate'], '12 B 640')

    def test_renter_two_days_out_does_not_see_the_plate(self):
        make_rental(
            self.renter_profile, self.car,
            pick_up_data_time=timezone.now() + timedelta(days=2),
            drop_of_data_time=timezone.now() + timedelta(days=4),
        )
        self.client.force_authenticate(user=self.renter)

        res = self.client.get(self.url())

        self.assertNotIn('plate', res.data)

    def test_renter_thirty_minutes_out_sees_the_plate(self):
        make_rental(
            self.renter_profile, self.car,
            pick_up_data_time=timezone.now() + timedelta(minutes=30),
            drop_of_data_time=timezone.now() + timedelta(days=2),
        )
        self.client.force_authenticate(user=self.renter)

        res = self.client.get(self.url())

        self.assertEqual(res.data['plate'], '12 B 640')

    def test_cancelled_rental_does_not_reveal_the_plate(self):
        rental = make_rental(
            self.renter_profile, self.car,
            pick_up_data_time=timezone.now() + timedelta(minutes=30),
            drop_of_data_time=timezone.now() + timedelta(days=2),
        )
        rental.status = 'cancelled'
        rental.save(update_fields=['status'])
        self.client.force_authenticate(user=self.renter)

        res = self.client.get(self.url())

        self.assertNotIn('plate', res.data)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_car_fields -v 2`
Expected: FAIL — `plate` is absent for the owner too, since nothing serializes it yet.

- [ ] **Step 3: Implement the rule**

In `apps/serializers/cars.py`, above `CarModelSerializer`:

```python
from datetime import timedelta

from django.utils import timezone

from apps.models import Rental

PLATE_REVEAL_WINDOW = timedelta(hours=1)


def plate_visible_to(car, user):
    """Who may read a car's number plate.

    The design promises the plate "appears an hour before handover", so it is withheld from
    everyone but the host and a customer whose rental is about to start or already running.
    """
    if not (user and user.is_authenticated):
        return False
    if car.author_id == user.id:
        return True

    return Rental.objects.filter(
        car=car,
        user__user=user,
        pick_up_data_time__lte=timezone.now() + PLATE_REVEAL_WINDOW,
        drop_of_data_time__gte=timezone.now(),
    ).exclude(status=Rental.Status.CANCELLED).exists()


class PlateFieldMixin:
    """Adds `plate` to the output only for readers entitled to it.

    `to_representation` rather than a SerializerMethodField: a method field would always emit
    the key, and the spec calls for the field to be absent, not null.
    """

    def to_representation(self, instance):
        data = super().to_representation(instance)
        user = getattr(self.context.get('request'), 'user', None)
        if plate_visible_to(instance, user):
            data['plate'] = instance.plate
        return data
```

Then make both read serializers use it, and add `seats` to their field tuples:

```python
class CarModelSerializer(PlateFieldMixin, ModelSerializer):
    ...
    class Meta:
        model = Car
        fields = ('id', 'model', 'brand', 'author', 'daily_price', 'rating', 'is_available',
                  'deposit', 'limit_km', 'seats', 'fuel_type', 'transmission_type', 'features')
```

```python
class CarDetailModelSerializer(PlateFieldMixin, ModelSerializer):
    ...
    class Meta:
        model = Car
        fields = ('id', 'model', 'brand', 'prices', 'rating', 'seats',
                  'features', 'similar_cars',
                  'images', 'author')
        lookup_fields = 'id', 'model'
```

`get_similar_cars` builds `CarModelSerializer(similar, many=True)` without context, so nested
cars never leak a plate. That is correct and deliberate — leave it.

Add `'plate'` and `'seats'` to `CarWriteSerializer.Meta.fields` so a host supplies both when listing.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/serializers/cars.py apps/tests/test_car_fields.py
git commit -m "feat: reveal a car's plate only an hour before handover"
```

---

### Task 3: Car coordinates

**Files:**
- Modify: `apps/models/cars.py`, `apps/serializers/cars.py`
- Test: `apps/tests/test_geo.py`

**Interfaces:**
- Produces: `Car.latitude`, `Car.longitude` — `DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)`.

Nullable because every existing row predates them. A car without coordinates is absent from proximity results but still appears in unfiltered listings.

- [ ] **Step 1: Write the failing test**

```python
"""Where a car is, and finding the ones near you."""

from decimal import Decimal

from rest_framework.test import APITestCase

from apps.models import Car
from apps.tests.factories import make_car, make_user


class CarLocationTests(APITestCase):
    def test_host_can_store_coordinates(self):
        car = make_car(
            author=make_user('998900000120'),
            plate='12 B 640',
            latitude=Decimal('41.311081'),
            longitude=Decimal('69.240562'),
        )

        stored = Car.objects.get(pk=car.pk)
        self.assertEqual(stored.latitude, Decimal('41.311081'))
        self.assertEqual(stored.longitude, Decimal('69.240562'))

    def test_coordinates_are_optional(self):
        car = make_car(author=make_user('998900000121'), plate='45 K 217')

        self.assertIsNone(Car.objects.get(pk=car.pk).latitude)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_geo -v 2`
Expected: FAIL — unexpected keyword arguments `latitude`, `longitude`

- [ ] **Step 3: Add the fields**

In `apps/models/cars.py`, inside `class Car`:

```python
    latitude = DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
```

Add `DecimalField` to the imports.

- [ ] **Step 4: Migrate**

Run: `.venv/bin/python manage.py makemigrations apps && .venv/bin/python manage.py migrate`

- [ ] **Step 5: Expose them**

Add `'latitude', 'longitude'` to `CarModelSerializer.Meta.fields`, `CarDetailModelSerializer.Meta.fields` and `CarWriteSerializer.Meta.fields`.

- [ ] **Step 6: Run tests**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add apps/models/cars.py apps/serializers/cars.py apps/migrations apps/tests/test_geo.py
git commit -m "feat: store a car's home coordinates"
```

---

### Task 4: Distance maths

**Files:**
- Create: `apps/geo.py`
- Test: `apps/tests/test_geo.py`

**Interfaces:**
- Produces: `haversine_km(lat1, lon1, lat2, lon2) -> float`, `bounding_box(lat, lon, radius_km) -> (min_lat, max_lat, min_lon, max_lon)`, `parse_near(value) -> (float, float)`.

Pure functions, no Django imports, so they test without a database.

- [ ] **Step 1: Write the failing test**

```python
from django.test import SimpleTestCase

from apps.geo import bounding_box, haversine_km, parse_near


class HaversineTests(SimpleTestCase):
    def test_distance_between_a_point_and_itself_is_zero(self):
        self.assertEqual(haversine_km(41.31, 69.24, 41.31, 69.24), 0.0)

    def test_one_degree_of_latitude_is_about_111_km(self):
        self.assertAlmostEqual(haversine_km(41.0, 69.0, 42.0, 69.0), 111.19, places=1)

    def test_known_tashkent_hop(self):
        # Chilonzor to Yunusobod, roughly 8 km apart.
        km = haversine_km(41.2756, 69.2034, 41.3494, 69.2894)
        self.assertGreater(km, 7)
        self.assertLess(km, 12)


class BoundingBoxTests(SimpleTestCase):
    def test_box_widens_with_longitude_near_the_equator(self):
        min_lat, max_lat, min_lon, max_lon = bounding_box(0.0, 0.0, 111.19)

        self.assertAlmostEqual(max_lat - min_lat, 2.0, places=1)
        self.assertAlmostEqual(max_lon - min_lon, 2.0, places=1)

    def test_longitude_span_grows_at_higher_latitude(self):
        _, _, min_lon, max_lon = bounding_box(60.0, 0.0, 111.19)

        # cos(60°) = 0.5, so a degree of longitude is half as wide; the box is twice as many.
        self.assertAlmostEqual(max_lon - min_lon, 4.0, places=1)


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_geo -v 2`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.geo'`

- [ ] **Step 3: Write `apps/geo.py`**

```python
"""Distance arithmetic for the "cars near you" search.

Deliberately plain trigonometry rather than PostGIS. The overlap constraint on Rental
already requires the btree_gist extension; a geospatial extension on top of that is a
deployment burden a few thousand cars do not justify.

The two functions work as a pair: `bounding_box` narrows the candidate rows in SQL, then
`haversine_km` refines the survivors so that "within 2 km" means a circle, not a square.
"""

from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0088
KM_PER_DEGREE_LAT = 110.574


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometres between two decimal-degree points."""
    lat1, lon1, lat2, lon2 = map(lambda v: radians(float(v)), (lat1, lon1, lat2, lon2))
    d_lat = lat2 - lat1
    d_lon = lon2 - lon1
    h = sin(d_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(d_lon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))


def bounding_box(lat, lon, radius_km):
    """The latitude/longitude square that encloses a circle of `radius_km` around a point.

    A degree of longitude narrows towards the poles, so the longitude span is divided by
    cos(latitude). Clamped at the poles, where that cosine reaches zero and the division
    would blow up.
    """
    lat = float(lat)
    lon = float(lon)
    radius_km = float(radius_km)

    lat_delta = radius_km / KM_PER_DEGREE_LAT
    shrink = cos(radians(lat))
    lon_delta = 180.0 if abs(shrink) < 1e-9 else radius_km / (KM_PER_DEGREE_LAT * abs(shrink))

    return (lat - lat_delta, lat + lat_delta, lon - lon_delta, lon + lon_delta)


def parse_near(value):
    """Read a `?near=<lat>,<lon>` parameter, or raise ValueError.

    Raising rather than returning None so the view can answer 400 with a field error. An
    unvalidated query parameter answering 500 is exactly the bug the 2026-08-16 audit found
    in search.
    """
    parts = str(value or '').split(',')
    if len(parts) != 2:
        raise ValueError('near must be "<latitude>,<longitude>".')

    try:
        lat, lon = float(parts[0]), float(parts[1])
    except (TypeError, ValueError):
        raise ValueError('near must be two decimal numbers.')

    if not -90.0 <= lat <= 90.0:
        raise ValueError('Latitude must be between -90 and 90.')
    if not -180.0 <= lon <= 180.0:
        raise ValueError('Longitude must be between -180 and 180.')

    return lat, lon
```

- [ ] **Step 4: Run tests**

Run: `.venv/bin/python manage.py test apps.tests.test_geo -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/geo.py apps/tests/test_geo.py
git commit -m "feat: haversine and bounding-box helpers for proximity search"
```

---

### Task 5: Proximity search on `GET /cars`

**Files:**
- Modify: `apps/views/cars.py` (`CarModelViewSet.get_queryset`, `list`)
- Modify: `apps/serializers/cars.py` (`CarModelSerializer`)
- Test: `apps/tests/test_geo.py`

**Interfaces:**
- Consumes: `haversine_km`, `bounding_box`, `parse_near` from Task 4.
- Produces: `GET /cars?near=<lat>,<lon>&radius_km=<n>`, results sorted nearest first, each row carrying `distance_km` (one decimal). The key is absent when `near` was not supplied.

- [ ] **Step 1: Write the failing test**

```python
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
        # Yunusobod, ~8 km away — outside.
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
        models = {row['model'] for row in self.rows(res)}
        self.assertEqual(models, {'Spark', 'Cobalt'})

    def test_results_are_sorted_nearest_first(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=2')

        models = [row['model'] for row in self.rows(res)]
        self.assertEqual(models, ['Spark', 'Cobalt'])

    def test_each_row_carries_its_distance(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=2')

        first = self.rows(res)[0]
        self.assertEqual(first['distance_km'], 0.0)

    def test_distance_is_absent_without_a_near_parameter(self):
        res = self.client.get('/en/api/v1/cars')

        self.assertNotIn('distance_km', self.rows(res)[0])

    def test_car_without_coordinates_still_appears_in_a_plain_listing(self):
        res = self.client.get('/en/api/v1/cars')

        models = {row['model'] for row in self.rows(res)}
        self.assertIn('Damas', models)

    def test_car_without_coordinates_is_absent_from_a_proximity_search(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=50')

        models = {row['model'] for row in self.rows(res)}
        self.assertNotIn('Damas', models)

    def test_malformed_near_is_a_400_not_a_500(self):
        res = self.client.get('/en/api/v1/cars?near=here')

        self.assertEqual(res.status_code, 400)

    def test_out_of_range_latitude_is_a_400(self):
        res = self.client.get('/en/api/v1/cars?near=91,69')

        self.assertEqual(res.status_code, 400)

    def test_malformed_radius_is_a_400(self):
        res = self.client.get('/en/api/v1/cars?near=41.2756,69.2034&radius_km=soon')

        self.assertEqual(res.status_code, 400)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_geo -v 2`
Expected: FAIL — `near` is ignored, so all four cars come back and there is no `distance_km`.

- [ ] **Step 3: Implement the filter**

In `apps/views/cars.py`, add imports:

```python
from rest_framework.exceptions import NotAuthenticated, ValidationError

from apps.geo import bounding_box, haversine_km, parse_near
```

Add to `CarModelViewSet`:

```python
    DEFAULT_RADIUS_KM = 2.0
    MAX_RADIUS_KM = 500.0

    def _near_params(self):
        """The validated `?near=` / `?radius_km=` pair, or None when `near` was not sent."""
        raw = self.request.query_params.get('near')
        if not raw:
            return None

        try:
            lat, lon = parse_near(raw)
        except ValueError as err:
            raise ValidationError({'near': str(err)})

        raw_radius = self.request.query_params.get('radius_km')
        if raw_radius in (None, ''):
            radius = self.DEFAULT_RADIUS_KM
        else:
            try:
                radius = float(raw_radius)
            except (TypeError, ValueError):
                raise ValidationError({'radius_km': 'radius_km must be a number.'})

        if radius <= 0 or radius > self.MAX_RADIUS_KM:
            raise ValidationError({'radius_km': f'radius_km must be between 0 and {self.MAX_RADIUS_KM}.'})

        return lat, lon, radius
```

Then, at the end of `get_queryset`, once the existing `list` filtering has been applied:

```python
        near = self._near_params()
        if near is None:
            return qs

        lat, lon, radius = near
        min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, radius)
        # The box is what keeps the row count sane; the circle test below is what makes
        # "within 2 km" true rather than "within a 2 km square".
        return qs.filter(
            latitude__isnull=False, longitude__isnull=False,
            latitude__gte=min_lat, latitude__lte=max_lat,
            longitude__gte=min_lon, longitude__lte=max_lon,
        )
```

Cursor pagination cannot order by a value the database does not hold, so the circle refinement and the sort happen in `list`:

```python
    def list(self, request, *args, **kwargs):
        near = self._near_params()
        if near is None:
            return super().list(request, *args, **kwargs)

        lat, lon, radius = near
        rows = []
        for car in self.filter_queryset(self.get_queryset()):
            distance = haversine_km(lat, lon, car.latitude, car.longitude)
            if distance <= radius:
                car.distance_km = round(distance, 1)
                rows.append(car)
        rows.sort(key=lambda c: c.distance_km)

        serializer = self.get_serializer(rows, many=True)
        return Response({'next_page': None, 'previous_page': None, 'data': serializer.data})
```

Import `Response` from `rest_framework.response`.

A proximity search returns one unpaginated page. The design asks "{n} cars within 2 km" — a
bounded neighbourhood, not a catalogue — and `MAX_RADIUS_KM` caps the blast radius.

In `apps/serializers/cars.py`, add to `CarModelSerializer`:

```python
    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Set by CarModelViewSet.list only for a proximity search; absent otherwise, so a
        # plain listing never implies a distance it did not measure.
        distance = getattr(instance, 'distance_km', None)
        if distance is not None:
            data['distance_km'] = distance
        return data
```

`PlateFieldMixin.to_representation` also runs — cooperative `super()` calls chain both.

- [ ] **Step 4: Run tests**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/views/cars.py apps/serializers/cars.py apps/tests/test_geo.py
git commit -m "feat: find cars within a radius of a point"
```

---

### Task 6: `Station` model and endpoint

**Files:**
- Create: `apps/models/stations.py`, `apps/serializers/stations.py`, `apps/views/stations.py`
- Modify: `apps/models/__init__.py`, `apps/serializers/__init__.py`, `apps/views/__init__.py`, `apps/urls.py`
- Test: `apps/tests/test_stations.py`

**Interfaces:**
- Produces: `Station(name, city, latitude, longitude, is_active)`; `GET /stations`, optional `?city=`.

- [ ] **Step 1: Write the failing test**

```python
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

        names = {row['name'] for row in self.rows(res)}
        self.assertNotIn('Old depot', names)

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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_stations -v 2`
Expected: FAIL — `ImportError: cannot import name 'Station'`

- [ ] **Step 3: Write the model**

`apps/models/stations.py`:

```python
from django.db.models import BooleanField, CharField, DecimalField

from apps.models.base import UUIDBaseModel


class Station(UUIDBaseModel):
    """A named handover point, as the "Pick up near" picker lists them.

    Separate from a car's own coordinates: a car sits wherever its host keeps it, while a
    station is a place both sides already know how to find.
    """

    name = CharField(max_length=120)
    city = CharField(max_length=80, db_index=True)
    latitude = DecimalField(max_digits=9, decimal_places=6)
    longitude = DecimalField(max_digits=9, decimal_places=6)
    is_active = BooleanField(default=True)

    class Meta:
        ordering = ('city', 'name')

    def __str__(self):
        return self.name
```

Register it in `apps/models/__init__.py`:

```python
from apps.models.stations import Station
```

and add `'Station'` to `__all__`.

- [ ] **Step 4: Write the serializer**

`apps/serializers/stations.py`:

```python
from rest_framework.serializers import ModelSerializer

from apps.models import Station


class StationModelSerializer(ModelSerializer):
    class Meta:
        model = Station
        fields = 'id', 'name', 'city', 'latitude', 'longitude'
```

Export it from `apps/serializers/__init__.py`.

- [ ] **Step 5: Write the view**

`apps/views/stations.py`:

```python
from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny

from apps.models import Station
from apps.serializers import StationModelSerializer


@extend_schema(tags=['Stations'], auth=[])
class StationListAPIView(ListAPIView):
    """Handover points, open to anonymous readers — the picker renders before sign-in."""

    serializer_class = StationModelSerializer
    permission_classes = [AllowAny]
    pagination_class = None

    def get_queryset(self):
        qs = Station.objects.filter(is_active=True)
        city = self.request.query_params.get('city')
        if city:
            qs = qs.filter(city__iexact=city)
        return qs
```

Export it from `apps/views/__init__.py`, then route it in `apps/urls.py` beside the other flat paths:

```python
    path('stations', StationListAPIView.as_view(), name='stations'),
```

- [ ] **Step 6: Migrate and run tests**

Run: `.venv/bin/python manage.py makemigrations apps && .venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add apps/models apps/serializers apps/views apps/urls.py apps/migrations apps/tests/test_stations.py
git commit -m "feat: named handover stations"
```

---

### Task 7: `Extra` catalogue

**Files:**
- Create: `apps/models/extras.py`, `apps/serializers/extras.py`
- Create: `apps/migrations/00XX_seed_extras.py` (data migration)
- Modify: `apps/models/__init__.py`, `apps/serializers/__init__.py`, `apps/urls.py`, `apps/views/cars.py` or a new view module
- Test: `apps/tests/test_pricing_extras.py`

**Interfaces:**
- Produces: `Extra(code, name, price_per_day, is_active)`, `RentalExtra(rental, extra, price_per_day)`; `GET /extras`.

- [ ] **Step 1: Write the failing test**

```python
"""Damage cover, extras and tax — the checkout screen's arithmetic."""

from rest_framework.test import APITestCase

from apps.models import Extra


class ExtraCatalogueTests(APITestCase):
    def test_seed_migration_loaded_the_four_extras(self):
        codes = set(Extra.objects.values_list('code', flat=True))

        self.assertEqual(codes, {'second_driver', 'unlimited_km', 'child_seat', 'delivery'})

    def test_seeded_rates_match_the_design(self):
        rates = dict(Extra.objects.values_list('code', 'price_per_day'))

        self.assertEqual(rates, {
            'second_driver': 6,
            'unlimited_km': 9,
            'child_seat': 5,
            'delivery': 11,
        })

    def test_catalogue_is_readable_anonymously(self):
        res = self.client.get('/en/api/v1/extras')

        self.assertEqual(res.status_code, 200)
        rows = res.data['data'] if isinstance(res.data, dict) else res.data
        self.assertEqual(len(rows), 4)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_pricing_extras -v 2`
Expected: FAIL — `cannot import name 'Extra'`

- [ ] **Step 3: Write the models**

`apps/models/extras.py`:

```python
from django.db.models import BooleanField, CASCADE, CharField, ForeignKey, PositiveIntegerField, PROTECT, SlugField

from apps.models.base import UUIDBaseModel


class Extra(UUIDBaseModel):
    """A per-day add-on a customer can put on a booking.

    A table rather than an enum because the list and its prices change without a deploy.
    """

    code = SlugField(max_length=40, unique=True)
    name = CharField(max_length=120)
    price_per_day = PositiveIntegerField()
    is_active = BooleanField(default=True)

    class Meta:
        ordering = ('name',)

    def __str__(self):
        return self.name


class RentalExtra(UUIDBaseModel):
    """One add-on on one booking, at the price it cost that day.

    `price_per_day` is snapshotted rather than read through the FK so that repricing the
    catalogue never rewrites the history of a completed booking. `Extra` is PROTECTed for
    the same reason — deleting a row would otherwise erase what a customer was charged for.
    """

    rental = ForeignKey('apps.Rental', CASCADE, related_name='extras')
    extra = ForeignKey('apps.Extra', PROTECT, related_name='selections')
    price_per_day = PositiveIntegerField()

    class Meta:
        unique_together = ('rental', 'extra')

    def __str__(self):
        return f'{self.extra} on {self.rental_id}'
```

Register both in `apps/models/__init__.py` and `__all__`.

- [ ] **Step 4: Write the seed data migration**

Run `makemigrations` first for the schema, then create the data migration by hand:

```python
from django.db import migrations

SEED = (
    ('second_driver', 'Second driver', 6),
    ('unlimited_km', 'Unlimited kilometres', 9),
    ('child_seat', 'Child seat', 5),
    ('delivery', 'Delivery to your address', 11),
)


def seed(apps, schema_editor):
    Extra = apps.get_model('apps', 'Extra')
    for code, name, price in SEED:
        Extra.objects.update_or_create(code=code, defaults={'name': name, 'price_per_day': price})


def unseed(apps, schema_editor):
    Extra = apps.get_model('apps', 'Extra')
    Extra.objects.filter(code__in=[code for code, _, _ in SEED]).delete()


class Migration(migrations.Migration):
    dependencies = [('apps', '00XX_extra_rentalextra')]
    operations = [migrations.RunPython(seed, unseed)]
```

Replace `00XX_extra_rentalextra` with the real name of the schema migration from the previous step.

- [ ] **Step 5: Serializer and endpoint**

`apps/serializers/extras.py`:

```python
from rest_framework.serializers import ModelSerializer

from apps.models import Extra


class ExtraModelSerializer(ModelSerializer):
    class Meta:
        model = Extra
        fields = 'id', 'code', 'name', 'price_per_day'
```

Add to `apps/views/stations.py` (both are small read-only catalogues; keeping them together
beats a module holding one view):

```python
from apps.models import Extra, Station
from apps.serializers import ExtraModelSerializer, StationModelSerializer


@extend_schema(tags=['Extras'], auth=[])
class ExtraListAPIView(ListAPIView):
    """The add-on catalogue the checkout screen renders."""

    queryset = Extra.objects.filter(is_active=True)
    serializer_class = ExtraModelSerializer
    permission_classes = [AllowAny]
    pagination_class = None
```

Route it: `path('extras', ExtraListAPIView.as_view(), name='extras'),`

- [ ] **Step 6: Run tests**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add apps/models apps/serializers apps/views apps/urls.py apps/migrations apps/tests/test_pricing_extras.py
git commit -m "feat: extras catalogue with seeded rates"
```

---

### Task 8: Cover, extras and tax in `pricing.py`

**Files:**
- Modify: `apps/pricing.py`
- Test: `apps/tests/test_pricing_extras.py`

**Interfaces:**
- Consumes: nothing from earlier tasks — pure arithmetic over plain values.
- Produces: `COVER_RATES` (dict), `LOCAL_TAX_RATE` (`Decimal`), `quote_rental(price_row, pick_up, drop_of, cover='standard', extra_rates=())` returning a `Quote` with `days`, `daily_rate`, `base_total`, `cover_total`, `extras_total`, `subtotal`, `tax`, `total_price`.

`quote_rental` keeps its existing three positional parameters and its `total_price` attribute, so the 78 existing tests and `factories.make_rental` keep working unchanged.

- [ ] **Step 1: Write the failing test**

```python
from datetime import timedelta
from decimal import Decimal

from django.test import SimpleTestCase
from django.utils import timezone

from apps.pricing import COVER_RATES, LOCAL_TAX_RATE, quote_rental


class FakePrice:
    daily_price = 100
    one_to_three_day = 100
    three_to_seven_day = 100
    seven_to_half_month = 100
    half_to_one_month = 100


class CoverAndExtrasTests(SimpleTestCase):
    def span(self, days):
        start = timezone.now() + timedelta(days=1)
        return start, start + timedelta(days=days)

    def test_standard_cover_adds_nothing(self):
        q = quote_rental(FakePrice(), *self.span(5), cover='standard')

        self.assertEqual(q.cover_total, 0)

    def test_own_cover_adds_nothing(self):
        q = quote_rental(FakePrice(), *self.span(5), cover='own')

        self.assertEqual(q.cover_total, 0)

    def test_zero_cover_costs_fourteen_a_day(self):
        q = quote_rental(FakePrice(), *self.span(5), cover='zero')

        self.assertEqual(COVER_RATES['zero'], 14)
        self.assertEqual(q.cover_total, 70)

    def test_extras_scale_with_days(self):
        q = quote_rental(FakePrice(), *self.span(5), extra_rates=(6, 9))

        self.assertEqual(q.extras_total, 75)

    def test_tax_is_nine_percent_of_the_subtotal(self):
        self.assertEqual(LOCAL_TAX_RATE, Decimal('0.09'))

        q = quote_rental(FakePrice(), *self.span(5), cover='zero', extra_rates=(6,))

        # base 500 + cover 70 + extras 30 = 600; 9% = 54
        self.assertEqual(q.subtotal, 600)
        self.assertEqual(q.tax, 54)
        self.assertEqual(q.total_price, 654)

    def test_tax_rounds_half_up(self):
        # 3 days at 100 = 300 base, no cover, no extras; 9% of 300 is 27 exactly.
        q = quote_rental(FakePrice(), *self.span(3))
        self.assertEqual(q.tax, 27)

        # One extra at 5/day for 1 day: subtotal 105, 9% = 9.45 -> 9.
        q = quote_rental(FakePrice(), *self.span(1), extra_rates=(5,))
        self.assertEqual(q.subtotal, 105)
        self.assertEqual(q.tax, 9)

    def test_defaults_match_the_old_signature_plus_tax(self):
        q = quote_rental(FakePrice(), *self.span(5))

        self.assertEqual(q.daily_rate, 100)
        self.assertEqual(q.base_total, 500)
        self.assertEqual(q.cover_total, 0)
        self.assertEqual(q.extras_total, 0)
        self.assertEqual(q.total_price, 545)

    def test_unknown_cover_is_treated_as_standard(self):
        q = quote_rental(FakePrice(), *self.span(5), cover='nonsense')

        self.assertEqual(q.cover_total, 0)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_pricing_extras -v 2`
Expected: FAIL — `cannot import name 'COVER_RATES'`

- [ ] **Step 3: Extend `apps/pricing.py`**

Replace the module docstring's scope paragraph, since it no longer holds:

```python
Scope: this prices the car, the damage cover and the extras. Cover rates and the extras
catalogue used to be front-end concepts with no model behind them; both are modelled now
(Rental.Cover and apps.models.extras.Extra), so the arithmetic lives here with the rest.
```

Add the imports and constants:

```python
from decimal import ROUND_HALF_UP, Decimal

# Damage cover. Three fixed options, so a dict rather than a table: `standard` is included in
# the rate and `own` is the customer's own policy, which is why both add nothing.
COVER_STANDARD = 'standard'
COVER_ZERO = 'zero'
COVER_OWN = 'own'
COVER_RATES = {COVER_STANDARD: 0, COVER_ZERO: 14, COVER_OWN: 0}

LOCAL_TAX_RATE = Decimal('0.09')
```

Extend the `Quote` dataclass:

```python
@dataclass(frozen=True)
class Quote:
    days: int
    daily_rate: int
    total_price: int
    base_total: int = 0
    cover_total: int = 0
    extras_total: int = 0
    subtotal: int = 0
    tax: int = 0
```

`days`, `daily_rate` and `total_price` keep their positions, so every existing construction
site and attribute read still works.

Replace `quote_rental`:

```python
def quote_rental(price_row, pick_up, drop_of, cover=COVER_STANDARD, extra_rates=()):
    """What a booking costs, in full.

    `cover` and `extra_rates` default to the no-op case, so a caller written before they
    existed gets the same figures it always did — plus tax, which is new money on every
    booking and is why RentCar_UI's lib/pricing.js has to grow the same 9% line.

    `extra_rates` is an iterable of per-day prices, not Extra rows, so this module stays
    free of model imports and testable without a database.
    """
    days = billable_days(pick_up, drop_of)
    rate = rate_for_days(price_row, days) or 0

    base_total = rate * days
    cover_total = COVER_RATES.get(cover, 0) * days
    extras_total = sum(int(r) for r in extra_rates) * days
    subtotal = base_total + cover_total + extras_total
    tax = int((Decimal(subtotal) * LOCAL_TAX_RATE).quantize(Decimal('1'), rounding=ROUND_HALF_UP))

    return Quote(
        days=days,
        daily_rate=rate,
        total_price=subtotal + tax,
        base_total=base_total,
        cover_total=cover_total,
        extras_total=extras_total,
        subtotal=subtotal,
        tax=tax,
    )
```

- [ ] **Step 4: Run the whole suite**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: Some existing pricing/booking tests may now fail because `total_price` includes tax. **Those are real failures, not tests to rewrite blindly** — read each one. A test asserting `total_price == rate * days` is asserting the old contract; update it to `rate * days * 1.09` rounded, and note the change in the commit message. A test asserting anything else that broke is a genuine regression.

- [ ] **Step 5: Commit**

```bash
git add apps/pricing.py apps/tests
git commit -m "feat: price damage cover, extras and local tax"
```

---

### Task 9: Cover and extras on `Rental`

**Files:**
- Modify: `apps/models/rentals.py`, `apps/serializers/rentals.py`
- Test: `apps/tests/test_pricing_extras.py`

**Interfaces:**
- Consumes: `quote_rental` from Task 8, `Extra`/`RentalExtra` from Task 7.
- Produces: `Rental.Cover` choices; `Rental.cover`, `.cover_total`, `.extras_total`, `.tax`; `POST /user/rentals` accepting `cover` and `extra_codes`.

- [ ] **Step 1: Write the failing test**

```python
from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.models import Rental
from apps.tests.factories import make_car, make_profile, make_user


class BookingWithExtrasTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000140')
        cls.renter = make_user('998900000141')
        cls.profile = make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640', daily_price=100)

    def setUp(self):
        self.client.force_authenticate(user=self.renter)

    def body(self, **extra):
        start = timezone.now() + timedelta(days=1)
        return {
            'car': str(self.car.id),
            'pick_up_location': 'Chilonzor',
            'drop_of_location': 'Chilonzor',
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=5)).isoformat(),
            **extra,
        }

    def test_booking_without_cover_or_extras_defaults_to_standard(self):
        res = self.client.post('/en/api/v1/user/rentals', self.body(), format='json')

        self.assertEqual(res.status_code, 201)
        rental = Rental.objects.get(pk=res.data['id'])
        self.assertEqual(rental.cover, Rental.Cover.STANDARD)
        self.assertEqual(rental.cover_total, 0)
        self.assertEqual(rental.extras_total, 0)
        self.assertEqual(rental.total_price, 545)

    def test_zero_cover_is_priced_and_stored(self):
        res = self.client.post('/en/api/v1/user/rentals', self.body(cover='zero'), format='json')

        self.assertEqual(res.status_code, 201)
        rental = Rental.objects.get(pk=res.data['id'])
        self.assertEqual(rental.cover_total, 70)
        self.assertEqual(rental.total_price, 622)

    def test_extras_are_attached_and_priced(self):
        res = self.client.post(
            '/en/api/v1/user/rentals',
            self.body(extra_codes=['second_driver', 'child_seat']),
            format='json',
        )

        self.assertEqual(res.status_code, 201)
        rental = Rental.objects.get(pk=res.data['id'])
        self.assertEqual(rental.extras.count(), 2)
        self.assertEqual(rental.extras_total, 55)

    def test_extra_price_is_snapshotted_against_a_later_repricing(self):
        from apps.models import Extra

        res = self.client.post(
            '/en/api/v1/user/rentals', self.body(extra_codes=['child_seat']), format='json',
        )
        rental = Rental.objects.get(pk=res.data['id'])

        Extra.objects.filter(code='child_seat').update(price_per_day=99)

        self.assertEqual(rental.extras.get().price_per_day, 5)
        self.assertEqual(Rental.objects.get(pk=rental.pk).extras_total, 25)

    def test_client_cannot_name_its_own_total(self):
        res = self.client.post(
            '/en/api/v1/user/rentals', self.body(total_price=1, cover='zero'), format='json',
        )

        self.assertEqual(res.status_code, 201)
        self.assertEqual(Rental.objects.get(pk=res.data['id']).total_price, 622)

    def test_unknown_extra_code_is_rejected(self):
        res = self.client.post(
            '/en/api/v1/user/rentals', self.body(extra_codes=['gold_plating']), format='json',
        )

        self.assertEqual(res.status_code, 400)

    def test_unknown_cover_is_rejected(self):
        res = self.client.post('/en/api/v1/user/rentals', self.body(cover='nonsense'), format='json')

        self.assertEqual(res.status_code, 400)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_pricing_extras -v 2`
Expected: FAIL — `Rental` has no attribute `Cover`

- [ ] **Step 3: Extend the model**

In `apps/models/rentals.py`, inside `class Rental`:

```python
    class Cover(TextChoices):
        STANDARD = 'standard', 'Standard'
        ZERO = 'zero', 'Zero excess'
        OWN = 'own', 'Own cover'
```

and, beside `daily_rate`:

```python
    cover = CharField(max_length=10, choices=Cover.choices, default=Cover.STANDARD)
    cover_total = PositiveIntegerField(default=0)
    extras_total = PositiveIntegerField(default=0)
    tax = PositiveIntegerField(default=0)
```

- [ ] **Step 4: Wire the serializer**

In `apps/serializers/rentals.py`, add to `RentModelSerializer`:

```python
    extra_codes = ListField(child=CharField(), write_only=True, required=False)

    class Meta:
        model = Rental
        exclude = 'user',
        read_only_fields = 'status', 'daily_rate', 'total_price', 'cover_total', 'extras_total', 'tax'

    def validate_extra_codes(self, value):
        found = set(Extra.objects.filter(code__in=value, is_active=True).values_list('code', flat=True))
        missing = [code for code in value if code not in found]
        if missing:
            raise ValidationError(f'Unknown extras: {", ".join(missing)}.')
        return value
```

`cover` needs no explicit validation — a `CharField` with `choices` rejects anything else with a 400 already.

Replace `create`:

```python
    def create(self, validated_data):
        """Price the booking here, so what the browser sent can never become what is charged."""
        codes = validated_data.pop('extra_codes', [])
        extras = list(Extra.objects.filter(code__in=codes, is_active=True))

        car = validated_data['car']
        quote = quote_rental(
            getattr(car, 'price', None),
            validated_data['pick_up_data_time'],
            validated_data['drop_of_data_time'],
            cover=validated_data.get('cover', Rental.Cover.STANDARD),
            extra_rates=[e.price_per_day for e in extras],
        )
        validated_data['daily_rate'] = quote.daily_rate
        validated_data['cover_total'] = quote.cover_total
        validated_data['extras_total'] = quote.extras_total
        validated_data['tax'] = quote.tax
        validated_data['total_price'] = quote.total_price

        rental = super().create(validated_data)
        for extra in extras:
            RentalExtra.objects.create(rental=rental, extra=extra, price_per_day=extra.price_per_day)
        return rental
```

Imports needed: `ListField` and `CharField` from `rest_framework.fields`, and `Extra`, `Rental`, `RentalExtra` from `apps.models`.

- [ ] **Step 5: Migrate and run the suite**

Run: `.venv/bin/python manage.py makemigrations apps && .venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add apps/models/rentals.py apps/serializers/rentals.py apps/migrations apps/tests/test_pricing_extras.py
git commit -m "feat: book with damage cover and extras"
```

---

### Task 10: `POST /rentals/quote`

**Files:**
- Modify: `apps/views/rentals.py`, `apps/urls.py`, `apps/views/__init__.py`
- Test: `apps/tests/test_pricing_extras.py`

**Interfaces:**
- Consumes: `quote_rental` (Task 8), `Extra` (Task 7).
- Produces: `POST /rentals/quote` → `{days, daily_rate, base_total, cover_total, extras_total, subtotal, tax, total_price}`, writing nothing.

The checkout screen needs a server-priced total before the customer commits. Duplicating the arithmetic in the app is how the two drift apart.

- [ ] **Step 1: Write the failing test**

```python
class QuoteEndpointTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000150')
        cls.renter = make_user('998900000151')
        make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640', daily_price=100)

    def setUp(self):
        self.client.force_authenticate(user=self.renter)

    def body(self, **extra):
        start = timezone.now() + timedelta(days=1)
        return {
            'car': str(self.car.id),
            'pick_up_data_time': start.isoformat(),
            'drop_of_data_time': (start + timedelta(days=5)).isoformat(),
            **extra,
        }

    def test_returns_the_full_breakdown(self):
        res = self.client.post('/en/api/v1/rentals/quote', self.body(cover='zero'), format='json')

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, {
            'days': 5, 'daily_rate': 100, 'base_total': 500,
            'cover_total': 70, 'extras_total': 0,
            'subtotal': 570, 'tax': 51, 'total_price': 621,
        })

    def test_quoting_writes_no_rental(self):
        before = Rental.objects.count()

        self.client.post('/en/api/v1/rentals/quote', self.body(), format='json')

        self.assertEqual(Rental.objects.count(), before)

    def test_quote_matches_what_booking_actually_charges(self):
        quoted = self.client.post('/en/api/v1/rentals/quote', self.body(cover='zero'), format='json')

        booked = self.client.post('/en/api/v1/user/rentals', {
            **self.body(cover='zero'),
            'pick_up_location': 'Chilonzor',
            'drop_of_location': 'Chilonzor',
        }, format='json')

        self.assertEqual(booked.status_code, 201)
        rental = Rental.objects.get(pk=booked.data['id'])
        self.assertEqual(quoted.data['total_price'], rental.total_price)

    def test_unknown_car_is_a_400(self):
        res = self.client.post('/en/api/v1/rentals/quote', self.body(
            car='00000000-0000-0000-0000-000000000000',
        ), format='json')

        self.assertEqual(res.status_code, 400)

    def test_quote_requires_signing_in(self):
        self.client.force_authenticate(user=None)

        res = self.client.post('/en/api/v1/rentals/quote', self.body(), format='json')

        self.assertIn(res.status_code, (401, 403))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_pricing_extras -v 2`
Expected: FAIL — 404, the route does not exist

- [ ] **Step 3: Write the serializer and view**

Add to `apps/serializers/rentals.py`:

```python
class RentalQuoteSerializer(Serializer):
    """Input for a dry-run price. Deliberately not a ModelSerializer — nothing is saved."""

    car = PrimaryKeyRelatedField(queryset=Car.objects.all())
    pick_up_data_time = DateTimeField()
    drop_of_data_time = DateTimeField()
    cover = ChoiceField(choices=Rental.Cover.choices, default=Rental.Cover.STANDARD)
    extra_codes = ListField(child=CharField(), required=False, default=list)

    def validate(self, attrs):
        if attrs['drop_of_data_time'] <= attrs['pick_up_data_time']:
            raise ValidationError({'drop_of_data_time': 'The return must come after the pick-up.'})
        return attrs
```

Add to `apps/views/rentals.py`:

```python
@extend_schema(tags=['Rentals'])
class RentalQuoteAPIView(APIView):
    """Price a booking without making one.

    The app shows a total before the customer commits; letting it compute that total itself
    is how the figure on screen and the figure charged drift apart.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = RentalQuoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        extras = Extra.objects.filter(code__in=data['extra_codes'], is_active=True)
        quote = quote_rental(
            getattr(data['car'], 'price', None),
            data['pick_up_data_time'],
            data['drop_of_data_time'],
            cover=data['cover'],
            extra_rates=[e.price_per_day for e in extras],
        )

        return Response({
            'days': quote.days,
            'daily_rate': quote.daily_rate,
            'base_total': quote.base_total,
            'cover_total': quote.cover_total,
            'extras_total': quote.extras_total,
            'subtotal': quote.subtotal,
            'tax': quote.tax,
            'total_price': quote.total_price,
        })
```

Route it **above** the router include in `apps/urls.py`:

```python
    path('rentals/quote', RentalQuoteAPIView.as_view(), name='rental_quote'),
```

- [ ] **Step 4: Run tests**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/views/rentals.py apps/serializers/rentals.py apps/urls.py apps/views/__init__.py apps/tests/test_pricing_extras.py
git commit -m "feat: price a booking without making one"
```

---

### Task 11: `Thread` and `Message` models

**Files:**
- Create: `apps/models/messaging.py`
- Modify: `apps/models/__init__.py`
- Test: `apps/tests/test_messaging.py`

**Interfaces:**
- Produces: `Thread(car, renter)` unique per pair, `Message(thread, sender, text, read_at)`; `Thread.host` property.

Keyed by car and renter, not by rental: the car-detail screen has a *Message* button, so a
renter must be able to open a conversation before any booking exists.

- [ ] **Step 1: Write the failing test**

```python
"""Renter ↔ host conversations."""

from django.db.utils import IntegrityError
from django.test import TestCase

from apps.models import Message, Thread
from apps.tests.factories import make_car, make_user


class ThreadModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000160')
        cls.renter = make_user('998900000161')
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def test_thread_pairs_a_car_with_a_renter(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)

        self.assertEqual(thread.car, self.car)
        self.assertEqual(thread.renter, self.renter)

    def test_host_is_read_through_the_car(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)

        self.assertEqual(thread.host, self.owner)

    def test_a_renter_has_only_one_thread_per_car(self):
        Thread.objects.create(car=self.car, renter=self.renter)

        with self.assertRaises(IntegrityError):
            Thread.objects.create(car=self.car, renter=self.renter)

    def test_messages_come_back_oldest_first(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        Message.objects.create(thread=thread, sender=self.renter, text='Is it free Friday?')
        Message.objects.create(thread=thread, sender=self.owner, text='It is.')

        texts = list(thread.messages.values_list('text', flat=True))
        self.assertEqual(texts, ['Is it free Friday?', 'It is.'])

    def test_a_message_starts_unread(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        message = Message.objects.create(thread=thread, sender=self.renter, text='Hello')

        self.assertIsNone(message.read_at)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_messaging -v 2`
Expected: FAIL — `cannot import name 'Thread'`

- [ ] **Step 3: Write the models**

`apps/models/messaging.py`:

```python
from django.db.models import CASCADE, DateTimeField, ForeignKey, TextField

from apps.models.base import CreatedBaseModel


class Thread(CreatedBaseModel):
    """One conversation between a car's host and one prospective or actual renter.

    Keyed by car and renter rather than by rental: the car-detail screen offers "Message"
    before anything is booked, so a thread has to be able to exist without a rental behind
    it. The host side is read through `car.author` rather than stored, so a car changing
    hands does not orphan the conversation.
    """

    car = ForeignKey('apps.Car', CASCADE, related_name='threads')
    renter = ForeignKey('apps.User', CASCADE, related_name='threads')

    class Meta:
        unique_together = ('car', 'renter')
        ordering = ('-created_at',)

    @property
    def host(self):
        return self.car.author

    def __str__(self):
        return f'{self.renter} · {self.car}'


class Message(CreatedBaseModel):
    """One line in a thread. `read_at` is set when the *other* party fetches the thread."""

    thread = ForeignKey('apps.Thread', CASCADE, related_name='messages')
    sender = ForeignKey('apps.User', CASCADE, related_name='sent_messages')
    text = TextField()
    read_at = DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('created_at',)

    def __str__(self):
        return self.text[:40]
```

Register both in `apps/models/__init__.py` and `__all__`.

- [ ] **Step 4: Migrate and run tests**

Run: `.venv/bin/python manage.py makemigrations apps && .venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/models apps/migrations apps/tests/test_messaging.py
git commit -m "feat: thread and message models"
```

---

### Task 12: Thread and message endpoints

**Files:**
- Create: `apps/serializers/messaging.py`, `apps/views/messaging.py`
- Modify: `apps/permissions.py`, `apps/urls.py`, `apps/serializers/__init__.py`, `apps/views/__init__.py`
- Test: `apps/tests/test_messaging.py`

**Interfaces:**
- Consumes: `Thread`, `Message` (Task 11).
- Produces: `GET /threads`, `POST /threads`, `GET /threads/<uuid>/messages`, `POST /threads/<uuid>/messages`; `IsThreadParticipant` permission.

- [ ] **Step 1: Write the failing test**

```python
from rest_framework.test import APITestCase

from apps.models import Message, Thread
from apps.tests.factories import make_car, make_user


class ThreadEndpointTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000170')
        cls.renter = make_user('998900000171')
        cls.stranger = make_user('998900000172')
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def rows(self, res):
        return res.data['data'] if isinstance(res.data, dict) else res.data

    def test_opening_a_thread_creates_it_once(self):
        self.client.force_authenticate(user=self.renter)

        first = self.client.post('/en/api/v1/threads', {'car': str(self.car.id)}, format='json')
        second = self.client.post('/en/api/v1/threads', {'car': str(self.car.id)}, format='json')

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data['id'], second.data['id'])
        self.assertEqual(Thread.objects.count(), 1)

    def test_a_host_cannot_message_their_own_car(self):
        self.client.force_authenticate(user=self.owner)

        res = self.client.post('/en/api/v1/threads', {'car': str(self.car.id)}, format='json')

        self.assertEqual(res.status_code, 400)

    def test_both_sides_see_the_thread_in_their_list(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)

        for user in (self.renter, self.owner):
            self.client.force_authenticate(user=user)
            res = self.client.get('/en/api/v1/threads')
            ids = {row['id'] for row in self.rows(res)}
            self.assertIn(str(thread.id), ids, f'{user} could not see the thread')

    def test_a_stranger_sees_no_threads(self):
        Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.stranger)

        res = self.client.get('/en/api/v1/threads')

        self.assertEqual(self.rows(res), [])

    def test_a_stranger_cannot_read_a_thread(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.stranger)

        res = self.client.get(f'/en/api/v1/threads/{thread.id}/messages')

        self.assertEqual(res.status_code, 404)

    def test_a_stranger_cannot_post_to_a_thread(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.stranger)

        res = self.client.post(
            f'/en/api/v1/threads/{thread.id}/messages', {'text': 'hello'}, format='json',
        )

        self.assertEqual(res.status_code, 404)
        self.assertEqual(Message.objects.count(), 0)

    def test_sender_cannot_be_spoofed(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.client.force_authenticate(user=self.renter)

        res = self.client.post(
            f'/en/api/v1/threads/{thread.id}/messages',
            {'text': 'hello', 'sender': str(self.owner.id)},
            format='json',
        )

        self.assertEqual(res.status_code, 201)
        self.assertEqual(Message.objects.get().sender, self.renter)

    def test_reading_a_thread_marks_incoming_messages_read(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        mine = Message.objects.create(thread=thread, sender=self.renter, text='out')
        theirs = Message.objects.create(thread=thread, sender=self.owner, text='in')
        self.client.force_authenticate(user=self.renter)

        self.client.get(f'/en/api/v1/threads/{thread.id}/messages')

        mine.refresh_from_db()
        theirs.refresh_from_db()
        self.assertIsNone(mine.read_at, 'own messages must not be marked read')
        self.assertIsNotNone(theirs.read_at)

    def test_thread_list_carries_the_unread_count(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        Message.objects.create(thread=thread, sender=self.owner, text='one')
        Message.objects.create(thread=thread, sender=self.owner, text='two')
        self.client.force_authenticate(user=self.renter)

        res = self.client.get('/en/api/v1/threads')

        self.assertEqual(self.rows(res)[0]['unread_count'], 2)

    def test_thread_list_carries_the_last_message(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        Message.objects.create(thread=thread, sender=self.owner, text='one')
        Message.objects.create(thread=thread, sender=self.owner, text='two')
        self.client.force_authenticate(user=self.renter)

        res = self.client.get('/en/api/v1/threads')

        self.assertEqual(self.rows(res)[0]['last_message']['text'], 'two')

    def test_signing_in_is_required(self):
        res = self.client.get('/en/api/v1/threads')

        self.assertIn(res.status_code, (401, 403))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_messaging -v 2`
Expected: FAIL — 404 on every route

- [ ] **Step 3: Add the permission**

In `apps/permissions.py`:

```python
class IsThreadParticipant(BasePermission):
    """Only the renter and the car's host may touch a thread.

    Enforced by filtering the queryset rather than by returning 403: a 403 confirms the row
    exists, which is the same leak the 2026-08-16 audit closed on rentals. Views using this
    narrow `get_queryset` to the caller's own threads, so anything else 404s naturally.
    """

    message = 'You are not part of this conversation.'

    def has_object_permission(self, request, view, obj):
        user_id = getattr(request.user, 'id', None)
        return obj.renter_id == user_id or obj.car.author_id == user_id
```

- [ ] **Step 4: Write the serializers**

`apps/serializers/messaging.py`:

```python
from rest_framework.fields import SerializerMethodField
from rest_framework.serializers import ModelSerializer

from apps.models import Message, Thread


class MessageModelSerializer(ModelSerializer):
    class Meta:
        model = Message
        fields = 'id', 'text', 'sender', 'read_at', 'created_at'
        # `sender` is bound from request.user in the view. Letting the body carry it would
        # let anyone write a line in somebody else's name.
        read_only_fields = 'sender', 'read_at', 'created_at'


class ThreadModelSerializer(ModelSerializer):
    car_model = SerializerMethodField()
    counterparty = SerializerMethodField()
    last_message = SerializerMethodField()
    unread_count = SerializerMethodField()

    class Meta:
        model = Thread
        fields = 'id', 'car', 'car_model', 'counterparty', 'last_message', 'unread_count', 'created_at'
        read_only_fields = 'created_at',

    def _me(self):
        return getattr(self.context.get('request'), 'user', None)

    def get_car_model(self, obj) -> str:
        return f'{obj.car.brand.name} {obj.car.model}'

    def get_counterparty(self, obj):
        """Whoever the reader is *not*. The app's header shows the other person's name."""
        me = self._me()
        other = obj.car.author if me and obj.renter_id == me.id else obj.renter
        return {'id': str(other.id), 'name': other.get_username()}

    def get_last_message(self, obj):
        last = obj.messages.last()
        return MessageModelSerializer(last).data if last else None

    def get_unread_count(self, obj) -> int:
        me = self._me()
        if not (me and me.is_authenticated):
            return 0
        return obj.messages.filter(read_at__isnull=True).exclude(sender=me).count()
```

- [ ] **Step 5: Write the views**

`apps/views/messaging.py`:

```python
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListCreateAPIView, get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.serializers import ValidationError
from rest_framework.views import APIView

from apps.models import Car, Message, Thread
from apps.serializers import MessageModelSerializer, ThreadModelSerializer


class ParticipantThreadsMixin:
    """The caller's own threads — as renter, or as the host of the car being discussed."""

    def participant_threads(self):
        user = self.request.user
        return Thread.objects.filter(
            Q(renter=user) | Q(car__author=user),
        ).select_related('car', 'car__brand', 'car__author', 'renter')


@extend_schema(tags=['Messaging'])
class ThreadListCreateAPIView(ParticipantThreadsMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        threads = self.participant_threads()
        serializer = ThreadModelSerializer(threads, many=True, context={'request': request})
        return Response(serializer.data)

    def post(self, request):
        """Get-or-create by car. 201 when it is new, 200 when it already existed."""
        car_id = request.data.get('car')
        car = get_object_or_404(Car, pk=car_id) if car_id else None
        if car is None:
            raise ValidationError({'car': 'This field is required.'})

        if car.author_id == request.user.id:
            raise ValidationError({'car': 'You cannot open a conversation about your own car.'})

        thread, created = Thread.objects.get_or_create(car=car, renter=request.user)
        serializer = ThreadModelSerializer(thread, context={'request': request})
        return Response(serializer.data, status=201 if created else 200)


@extend_schema(tags=['Messaging'])
class ThreadMessageListCreateAPIView(ParticipantThreadsMixin, ListCreateAPIView):
    serializer_class = MessageModelSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_thread(self):
        # Scoped to the caller's own threads, so somebody else's is a 404 rather than a 403 —
        # a 403 would confirm the thread exists.
        return get_object_or_404(self.participant_threads(), pk=self.kwargs['pk'])

    def get_queryset(self):
        return self.get_thread().messages.select_related('sender')

    def list(self, request, *args, **kwargs):
        thread = self.get_thread()
        # Fetching a thread is what "reading" means here; only the other side's lines count.
        thread.messages.filter(read_at__isnull=True).exclude(sender=request.user).update(
            read_at=timezone.now(),
        )
        serializer = self.get_serializer(thread.messages.select_related('sender'), many=True)
        return Response(serializer.data)

    def perform_create(self, serializer):
        serializer.save(thread=self.get_thread(), sender=self.request.user)
```

Route both in `apps/urls.py`:

```python
    path('threads', ThreadListCreateAPIView.as_view(), name='threads'),
    path('threads/<uuid:pk>/messages', ThreadMessageListCreateAPIView.as_view(), name='thread_messages'),
```

- [ ] **Step 6: Run tests**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add apps/serializers apps/views apps/permissions.py apps/urls.py apps/tests/test_messaging.py
git commit -m "feat: renter and host messaging endpoints"
```

---

### Task 13: Owner trust statistics

**Files:**
- Create: `apps/stats.py`
- Modify: `apps/serializers/cars.py` (`CarDetailModelSerializer`)
- Test: `apps/tests/test_owner_stats.py`

**Interfaces:**
- Consumes: `Message`, `Thread` (Task 11), `Rental`, `Car`.
- Produces: `owner_stats(user) -> dict` with `hosting_since`, `trips_hosted`, `rating`, `response_rate`, `response_time`; exposed as `owner` on car detail.

The design carries two distinct numbers and they must not be conflated: `response_time` is a
latency bucket ("within an hour"), `response_rate` is a percentage. Both are null until the
owner has replied at least three times, and the app omits the line rather than printing zero.

- [ ] **Step 1: Write the failing test**

```python
"""What a car's detail page says about the person behind it."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.models import Message, Rental, Thread
from apps.stats import MIN_REPLIES_FOR_STATS, owner_stats
from apps.tests.factories import make_car, make_profile, make_rental, make_user


class OwnerStatsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user('998900000180')
        cls.renter = make_user('998900000181')
        cls.profile = make_profile(cls.renter)
        cls.car = make_car(author=cls.owner, plate='12 B 640')

    def reply_after(self, thread, minutes):
        asked = Message.objects.create(thread=thread, sender=self.renter, text='?')
        Message.objects.create(thread=thread, sender=self.owner, text='!')
        # auto_now_add ignores an assigned value, so rewrite the row directly.
        Message.objects.filter(pk=asked.pk).update(created_at=timezone.now() - timedelta(minutes=minutes))

    def test_hosting_since_is_the_year_they_joined(self):
        stats = owner_stats(self.owner)

        self.assertEqual(stats['hosting_since'], self.owner.date_joined.year)

    def test_trips_hosted_counts_only_completed_rentals(self):
        make_rental(self.profile, self.car, days_from_now=1, status=Rental.Status.COMPLETED)
        make_rental(self.profile, self.car, days_from_now=40, status=Rental.Status.CANCELLED)

        self.assertEqual(owner_stats(self.owner)['trips_hosted'], 1)

    def test_stats_are_null_before_three_replies(self):
        thread = Thread.objects.create(car=self.car, renter=self.renter)
        self.reply_after(thread, 10)

        stats = owner_stats(self.owner)
        self.assertIsNone(stats['response_rate'])
        self.assertIsNone(stats['response_time'])

    def test_response_time_buckets_a_fast_owner_within_an_hour(self):
        for i in range(MIN_REPLIES_FOR_STATS):
            car = make_car(author=self.owner, plate=f'99 X {i:03d}')
            thread = Thread.objects.create(car=car, renter=self.renter)
            self.reply_after(thread, 10)

        self.assertEqual(owner_stats(self.owner)['response_time'], 'within_an_hour')

    def test_response_time_buckets_a_slow_owner(self):
        for i in range(MIN_REPLIES_FOR_STATS):
            car = make_car(author=self.owner, plate=f'88 X {i:03d}')
            thread = Thread.objects.create(car=car, renter=self.renter)
            self.reply_after(thread, 60 * 30)

        self.assertEqual(owner_stats(self.owner)['response_time'], 'over_a_day')

    def test_response_rate_is_a_percentage_of_threads_replied_to(self):
        for i in range(MIN_REPLIES_FOR_STATS):
            car = make_car(author=self.owner, plate=f'77 X {i:03d}')
            thread = Thread.objects.create(car=car, renter=self.renter)
            self.reply_after(thread, 10)

        silent_car = make_car(author=self.owner, plate='77 X 999')
        silent = Thread.objects.create(car=silent_car, renter=self.renter)
        Message.objects.create(thread=silent, sender=self.renter, text='anyone?')

        # Replied to 3 of 4 threads.
        self.assertEqual(owner_stats(self.owner)['response_rate'], 75)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python manage.py test apps.tests.test_owner_stats -v 2`
Expected: FAIL — `No module named 'apps.stats'`

- [ ] **Step 3: Write `apps/stats.py`**

```python
"""Owner trust figures for the car-detail screen.

Every number here is read off data the app already holds. Nothing is stored and nothing is
estimated: when there is not enough history to answer honestly the answer is None, and the
client omits the line rather than printing a zero that reads like a bad score.
"""

from datetime import timedelta
from statistics import median

from django.db.models import Avg

from apps.models import Car, Message, Rental, Thread

MIN_REPLIES_FOR_STATS = 3

WITHIN_AN_HOUR = 'within_an_hour'
WITHIN_A_DAY = 'within_a_day'
OVER_A_DAY = 'over_a_day'


def _reply_delays(user):
    """Seconds between each message the owner received and their next message in that thread.

    One delay per thread — the first reply is what the figure is about. Threads the owner
    never answered contribute no delay, but still count towards the response *rate*.
    """
    delays = []
    threads = Thread.objects.filter(car__author=user).prefetch_related('messages')

    for thread in threads:
        incoming = None
        for message in thread.messages.all():
            if message.sender_id != user.id:
                if incoming is None:
                    incoming = message.created_at
            elif incoming is not None:
                delays.append((message.created_at - incoming).total_seconds())
                break
    return delays


def _bucket(seconds):
    if seconds <= timedelta(hours=1).total_seconds():
        return WITHIN_AN_HOUR
    if seconds <= timedelta(days=1).total_seconds():
        return WITHIN_A_DAY
    return OVER_A_DAY


def owner_stats(user):
    """The `owner` object car detail carries. Never raises; unknown figures come back None."""
    trips_hosted = Rental.objects.filter(
        car__author=user, status=Rental.Status.COMPLETED,
    ).count()

    rating = Car.objects.filter(author=user).aggregate(v=Avg('reviews__stars'))['v']

    delays = _reply_delays(user)
    threads_with_incoming = Thread.objects.filter(
        car__author=user, messages__isnull=False,
    ).exclude(messages__sender=user).distinct().count() + len(delays)

    if len(delays) < MIN_REPLIES_FOR_STATS:
        response_rate = None
        response_time = None
    else:
        response_rate = round(100 * len(delays) / threads_with_incoming) if threads_with_incoming else None
        response_time = _bucket(median(delays))

    return {
        'hosting_since': user.date_joined.year,
        'trips_hosted': trips_hosted,
        'rating': round(rating, 1) if rating is not None else None,
        'response_rate': response_rate,
        'response_time': response_time,
    }
```

- [ ] **Step 4: Expose it on car detail**

In `apps/serializers/cars.py`, add to `CarDetailModelSerializer`:

```python
    owner = SerializerMethodField()

    def get_owner(self, obj):
        from apps.stats import owner_stats

        stats = owner_stats(obj.author)
        return {'name': obj.author.get_username(), **stats}
```

and add `'owner'` to its `Meta.fields`. The import is function-local to keep
`apps.stats` — which imports models — out of the serializer module's import cycle.

- [ ] **Step 5: Run the suite**

Run: `.venv/bin/python manage.py test apps.tests --noinput`
Expected: PASS

- [ ] **Step 6: Lint and full check**

Run: `make check`
Expected: flake8 clean, isort clean, all tests green.

- [ ] **Step 7: Commit**

```bash
git add apps/stats.py apps/serializers/cars.py apps/tests/test_owner_stats.py
git commit -m "feat: owner trust statistics on car detail"
```

---

## Done When

- `make check` is green: flake8, isort, and the full suite.
- The original 78 tests still pass unmodified, except where Task 8 legitimately changed the
  pricing contract (tax) — those changes are called out in that task's commit message.
- `GET /cars?near=…`, `GET /stations`, `GET /extras`, `POST /rentals/quote`, `GET|POST
  /threads` and `GET|POST /threads/<id>/messages` all answer.
- **Follow-up recorded, not done here:** `RentCar_UI/src/lib/pricing.js` must gain the same
  9% tax line, or the web checkout will understate the total against a booking the server
  prices with tax. That is phase 2 work.
