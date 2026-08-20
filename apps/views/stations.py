from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny

from apps.models import Extra, Station
from apps.serializers import ExtraModelSerializer, StationModelSerializer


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


@extend_schema(tags=['Extras'], auth=[])
class ExtraListAPIView(ListAPIView):
    """The add-on catalogue the checkout screen renders."""

    queryset = Extra.objects.filter(is_active=True)
    serializer_class = ExtraModelSerializer
    permission_classes = [AllowAny]
    pagination_class = None
