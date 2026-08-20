from apps.models import news  # noqa: F401  (registers the module for Django)
from apps.models.cars import Car, CarBrand, CarCategory, CarFeature, CarImage, CarPrice, Feature
from apps.models.extras import Extra, RentalExtra
from apps.models.messaging import Message, Thread
from apps.models.news import New
from apps.models.rentals import Rental
from apps.models.stations import Station
from apps.models.users import User, UserProfile

__all__ = ['User', 'Car', 'CarCategory',
           'New', 'Feature', 'CarBrand',
           'CarImage', 'CarPrice', "Rental",
           'CarFeature', 'UserProfile', 'Station',
           'Extra', 'RentalExtra',
           'Thread', 'Message']
