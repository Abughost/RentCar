"""Minimal object builders for the API tests.

Deliberately hand-rolled rather than factory_boy: the graph a rental needs is small
(user → profile, brand/category/colour → car → price) and adding a test-only dependency
to a project that has none is not worth it.
"""

from datetime import date, timedelta

from django.utils import timezone

from apps.models import Car, CarBrand, CarCategory, CarPrice, Rental, User, UserProfile
from apps.models.cars import CarColor
from apps.pricing import quote_rental


def make_user(contact, password='TestPass123!', **extra):
    return User.objects.create_user(contact=contact, password=password, **extra)


def make_profile(user, **extra):
    defaults = {
        'first_name': 'Test',
        'last_name': 'User',
        'data_of_birth': date(1990, 1, 1),
        'driver_licence_date_of_issue': date(2020, 1, 1),
        'id_card_number': 'AA1234567',
        'personal_number': '12345678901234',
        'driver_licence_number': 'DL1234567',
    }
    return UserProfile.objects.create(user=user, **{**defaults, **extra})


def make_car(author, *, daily_price=100, is_available=True, **extra):
    brand = CarBrand.objects.first() or CarBrand.objects.create(name='Chevrolet')
    category = CarCategory.objects.first() or CarCategory.objects.create(name='Sedan')
    colour = CarColor.objects.first() or CarColor.objects.create(name='White')

    car = Car.objects.create(
        model=extra.pop('model', 'Cruze'),
        brand=brand,
        category=category,
        color=colour,
        year=date(2022, 1, 1),
        author=author,
        is_available=is_available,
        **extra,
    )
    CarPrice.objects.create(
        car=car,
        daily_price=daily_price,
        one_to_three_day=daily_price,
        three_to_seven_day=daily_price,
        seven_to_half_month=daily_price,
        half_to_one_month=daily_price,
    )
    return car


def make_rental(profile, car, *, days_from_now=1, length_days=3, **extra):
    # Explicit timestamps win outright — they let a test say "started 2 hours ago" without
    # fighting day-granularity math to land inside the current hour.
    pick_up = extra.pop('pick_up_data_time', None) or timezone.now() + timedelta(days=days_from_now)
    drop_of = extra.pop('drop_of_data_time', None) or pick_up + timedelta(days=length_days)

    # Priced the same way the real create path (RentModelSerializer) prices a booking, so a
    # factory-made rental looks like production data rather than a $0 placeholder.
    quote = quote_rental(getattr(car, 'price', None), pick_up, drop_of)
    extra.setdefault('daily_rate', quote.daily_rate)
    extra.setdefault('total_price', quote.total_price)

    return Rental.objects.create(
        car=car,
        user=profile,
        pick_up_location=extra.pop('pick_up_location', 'Northgate'),
        drop_of_location=extra.pop('drop_of_location', 'Northgate'),
        pick_up_data_time=pick_up,
        drop_of_data_time=drop_of,
        **extra,
    )
