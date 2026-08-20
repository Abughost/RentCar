from rest_framework.serializers import ModelSerializer

from apps.models import Station


class StationModelSerializer(ModelSerializer):
    class Meta:
        model = Station
        fields = 'id', 'name', 'city', 'latitude', 'longitude'
