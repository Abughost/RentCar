from rest_framework.serializers import ModelSerializer

from apps.models import Extra


class ExtraModelSerializer(ModelSerializer):
    class Meta:
        model = Extra
        fields = 'id', 'code', 'name', 'price_per_day'
