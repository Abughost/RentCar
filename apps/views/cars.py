from django.db.models import Avg
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.exceptions import NotAuthenticated
from rest_framework.filters import SearchFilter
from rest_framework.generics import DestroyAPIView, ListCreateAPIView, UpdateAPIView
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.viewsets import ModelViewSet

from apps.filters import CarPriceFilter
from apps.models import Car, CarBrand, CarCategory
from apps.models.cars import CarColor
from apps.paginations import CustomCursorPagination
from apps.permissions import IsAdminOrReadOnly, IsOwnerOrStaffOrReadOnly, IsRegisteredOrReadOnly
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
    # two reverse relations it walks, which otherwise cost one query per car in the list.
    queryset = (
        Car.objects.select_related('brand', 'price')
        .prefetch_related('features')
        .annotate(rating=Avg('reviews__stars'))
    )
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = CarPriceFilter
    # `brand_name` is not a field — the FK is `brand`, so the path has to be `brand__name`.
    # As written it raised FieldError and answered 500 for every ?search= request.
    search_fields = 'brand__name', 'model'
    permission_classes = [IsRegisteredOrReadOnly, IsOwnerOrStaffOrReadOnly]
    pagination_class = CustomCursorPagination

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

        return qs.filter(is_available=True)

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
