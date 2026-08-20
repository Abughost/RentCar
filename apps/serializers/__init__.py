from apps.serializers.auth import LoginSerializer, SendCodeSerializer, VerifyCodeSerializer
from apps.serializers.cars import (
    CarBrandModelSerializer, CarCategoryModelSerializer, CarColorModelSerializer, CarDetailModelSerializer,
    CarModelSerializer, CarWriteSerializer,
)
from apps.serializers.news import NewsModelSerializer
from apps.serializers.rentals import HostRentalSerializer, RentModelSerializer
from apps.serializers.stations import StationModelSerializer
from apps.serializers.user import UserModelSerializer, VerifiedUserModelSerializer

__all__ = ['CarModelSerializer', 'CarDetailModelSerializer', 'CarWriteSerializer',
           'CarBrandModelSerializer', 'CarCategoryModelSerializer', 'CarColorModelSerializer',
           'RentModelSerializer', 'HostRentalSerializer', 'LoginSerializer',
           'SendCodeSerializer', 'VerifyCodeSerializer',
           'UserModelSerializer', 'VerifiedUserModelSerializer',
           'NewsModelSerializer', 'StationModelSerializer']
