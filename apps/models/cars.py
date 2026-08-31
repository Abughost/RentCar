from django.core.validators import RegexValidator
from django.db.models import (
    CASCADE, BooleanField, CharField, DateField, DecimalField, ForeignKey, ImageField, IntegerField, ManyToManyField,
    OneToOneField, PositiveSmallIntegerField, TextChoices,
)
from django_ckeditor_5.fields import CKEditor5Field

from apps.models.base import CreatedBaseModel, UUIDBaseModel
from apps.utils import PLATE_LETTERS

# Region, letter, 3-digit serial, 2-letter suffix — e.g. "01 A 123 BC". Admin edits go through
# this; the API write path normalises to the same shape via apps.utils.normalize_plate, which
# also accepts looser spacing than this strict, already-canonical form requires.
PLATE_REGEX = RegexValidator(
    rf'^\d{{2}} [{PLATE_LETTERS}] \d{{3}} [{PLATE_LETTERS}]{{2}}$|^UNSET$',
    'Plate must match the Uzbekistan format: "01 A 123 BC".',
)


class CarCategory(UUIDBaseModel):
    name = CharField(max_length=50)

    def __str__(self):
        return self.name


class CarBrand(UUIDBaseModel):
    name = CharField(max_length=50)
    logo = ImageField(upload_to='car/icons/brand_logo/%Y/%m/%d/')

    def __str__(self):
        return self.name


class CarColor(UUIDBaseModel):
    name = CharField(max_length=155)

    def __str__(self):
        return self.name


class CarPrice(CreatedBaseModel):
    # A car has one price, not several — the serializer always took `.first()`, and nothing
    # in the app ever wrote a second row. OneToOne makes that guarantee real and lets the
    # write path use `Car.price` instead of `Car.price.first()`.
    car = OneToOneField('apps.Car', CASCADE, related_name='price')
    daily_price = IntegerField()
    one_to_three_day = IntegerField()
    three_to_seven_day = IntegerField()
    seven_to_thirty_day = IntegerField()
    over_thirty_day = IntegerField()


class Car(CreatedBaseModel):
    class FuelType(TextChoices):
        GAS = 'gas', 'Gas'
        ELECTRIC = 'electric', 'Electric'
        HYBRID = 'hybrid', 'Hybrid'

    class TransmissionType(TextChoices):
        MANUAL = 'manual', 'Manual',
        AUTOMATIC = 'automatic', 'Automatic'

    model = CharField(max_length=100)
    # 'UNSET' rather than a plausible-looking placeholder: a real plate cannot be invented,
    # and rows predating this column have to be visibly incomplete rather than quietly wrong.
    # The validator exempts it for that reason — only a plate someone actually typed in has to
    # match the Uzbekistan format.
    plate = CharField(max_length=20, default='UNSET', validators=[PLATE_REGEX])
    seats = PositiveSmallIntegerField(default=5)
    # Where the car actually sits, for the "cars within 2 km" search. Nullable because every
    # existing row predates it; a car without coordinates is simply absent from proximity
    # results and still appears in an unfiltered listing.
    latitude = DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    brand = ForeignKey('CarBrand', CASCADE, related_name='brand')
    category = ForeignKey('CarCategory', CASCADE, related_name='type')
    color = ForeignKey('CarColor', CASCADE, related_name='color')
    year = DateField()
    deposit = IntegerField(default=0)
    limit_km = IntegerField(default=0)
    fuel_type = CharField(max_length=15, choices=FuelType.choices, default=FuelType.GAS)
    transmission_type = CharField(max_length=15, choices=TransmissionType.choices, default=TransmissionType.AUTOMATIC)
    features = ManyToManyField('apps.Feature', through='apps.CarFeature')
    is_available = BooleanField(default=True)
    author = ForeignKey('apps.User', CASCADE, related_name='author')

    def __str__(self):
        return self.model


class CarFeature(UUIDBaseModel):
    car = ForeignKey("apps.Car", CASCADE)
    feature = ForeignKey("apps.Feature", CASCADE)


class CarImage(UUIDBaseModel):
    car = ForeignKey('Car', CASCADE, related_name='images')
    image = ImageField(upload_to='car/images/%Y/%m/%d/')


class Feature(UUIDBaseModel):
    icon = ImageField(upload_to='car/icons/features/%Y/%m/%d/')
    name = CharField(max_length=155)
    description = CharField(max_length=155)

    def __str__(self):
        return self.name


class Reviews(UUIDBaseModel):
    car = ForeignKey('apps.Car', CASCADE, related_name='reviews')
    user = ForeignKey('apps.User', CASCADE, related_name='reviews')
    stars = IntegerField()
    comment = CKEditor5Field()
