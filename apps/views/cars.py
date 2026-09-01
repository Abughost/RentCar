from django.db.models import Avg
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.exceptions import NotAuthenticated, ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.generics import DestroyAPIView, ListCreateAPIView, UpdateAPIView
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from apps.filters import CarPriceFilter
from apps.geo import bounding_box, haversine_km, parse_near
from apps.models import Car, CarBrand, CarCategory
from apps.models.cars import CarColor
from apps.paginations import CustomCursorPagination
from apps.permissions import IsAdminOrReadOnly, IsOwnerAccount, IsOwnerOrStaffOrReadOnly, IsRegisteredOrReadOnly
from apps.serializers import (
    CarBrandModelSerializer, CarCategoryModelSerializer, CarColorModelSerializer, CarDetailModelSerializer,
    CarModelSerializer, CarWriteSerializer,
)


@extend_schema_view(list=extend_schema(auth=[]),
                    retrieve=extend_schema(auth=[]))
@extend_schema(tags=['Cars'])
class CarModelViewSet(ModelViewSet):
    """The fleet — and, since P2P listing opened up, every host's own cars too.

    `IsAdminOrReadOnly` used to gate every write, so `POST /cars` was staff-only and the
    front end's "List your car" flow had nowhere real to send a listing. `IsRegisteredOrReadOnly`
    admits any verified member to create; `IsOwnerOrStaffOrReadOnly` then confines edits and
    deletes to the car's own author (staff keep moderating everything, as before).
    """

    # select_related covers the brand column the serializer reads; prefetch_related covers the
    # reverse relations it walks, which otherwise cost one query per car in the list.
    queryset = (
        Car.objects.select_related('brand', 'price')
        .prefetch_related('features', 'images')
        .annotate(rating=Avg('reviews__stars'))
    )
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = CarPriceFilter
    # `brand_name` is not a field — the FK is `brand`, so the path has to be `brand__name`.
    # As written it raised FieldError and answered 500 for every ?search= request.
    search_fields = 'brand__name', 'model'
    permission_classes = [IsRegisteredOrReadOnly, IsOwnerAccount, IsOwnerOrStaffOrReadOnly]
    pagination_class = CustomCursorPagination

    DEFAULT_RADIUS_KM = 2.0
    MAX_RADIUS_KM = 500.0

    def _near_params(self):
        """The validated `?near=` / `?radius_km=` pair, or None when `near` was not sent.

        Every failure here is a 400 with a field error. An unvalidated query parameter
        answering 500 is the bug the 2026-08-16 audit found in search, and this is the same
        shape of parameter.
        """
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
            raise ValidationError(
                {'radius_km': f'radius_km must be above 0 and at most {self.MAX_RADIUS_KM}.'})

        return lat, lon, radius

    def get_queryset(self):
        qs = super().get_queryset()

        # A single lookup (retrieve/update/destroy) is never filtered by availability — a
        # host has to be able to reach their own paused car to un-pause it, and the
        # permission classes above already decide who may read or write it.
        if self.action != 'list':
            return qs

        if self.request.query_params.get('mine') == 'true':
            user = self.request.user
            if not (user and user.is_authenticated):
                raise NotAuthenticated('Sign in to see your own listings.')
            return qs.filter(author=user)

        qs = qs.filter(is_available=True)

        near = self._near_params()
        if near is None:
            return qs

        lat, lon, radius = near
        min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, radius)
        # The box is what keeps the row count sane; `list` then refines it to a real circle.
        # A car with no coordinates drops out here rather than being guessed at.
        return qs.filter(
            latitude__isnull=False, longitude__isnull=False,
            latitude__gte=min_lat, latitude__lte=max_lat,
            longitude__gte=min_lon, longitude__lte=max_lon,
        )

    def list(self, request, *args, **kwargs):
        """A proximity search answers as one unpaginated page, sorted nearest first.

        Cursor pagination cannot order by a value the database does not hold, and the design
        asks "{n} cars within 2 km" — a bounded neighbourhood rather than a catalogue.
        MAX_RADIUS_KM is what stops that from becoming the whole fleet.
        """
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

    def get_serializer_class(self):
        if self.action == 'list':
            return CarModelSerializer
        if self.action in ('create', 'update', 'partial_update'):
            return CarWriteSerializer
        return CarDetailModelSerializer


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Car Brand & Categories'])
class CarBrandListCreateAPIView(ListCreateAPIView):
    queryset = CarBrand.objects.all()
    serializer_class = CarBrandModelSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsAdminOrReadOnly]


@extend_schema(tags=['Car Brand & Categories'])
class CarBrandUpdateDestroyAPIView(UpdateAPIView, DestroyAPIView):
    queryset = CarBrand.objects.all()
    serializer_class = CarBrandModelSerializer
    permission_classes = [IsAuthenticated, IsAdminOrReadOnly]
    lookup_field = 'name'


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Car Brand & Categories'])
class CarTypeListCreateAPIView(ListCreateAPIView):
    queryset = CarCategory.objects.all()
    serializer_class = CarCategoryModelSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsAdminOrReadOnly]


@extend_schema(tags=['Car Brand & Categories'])
class CarCategoryRetrieveUpdateDestroyAPIView(UpdateAPIView, DestroyAPIView):
    queryset = CarCategory.objects.all()
    serializer_class = CarCategoryModelSerializer
    permission_classes = [IsAuthenticated, IsAdminOrReadOnly]
    lookup_field = 'name'


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Car Brand & Categories'])
class CarColorListCreateAPIView(ListCreateAPIView):
    """Read-only in practice — no listing flow writes here yet — but open like brand/category
    for the same reason: an admin should be able to add a colour without a migration."""

    queryset = CarColor.objects.all()
    serializer_class = CarColorModelSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsAdminOrReadOnly]
