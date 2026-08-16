from django.db.models import Avg
from drf_spectacular.utils import extend_schema_field
from rest_framework.fields import (
    CurrentUserDefault, HiddenField, ImageField, IntegerField, ListField, SerializerMethodField,
)
from rest_framework.relations import PrimaryKeyRelatedField
from rest_framework.serializers import CharField, ModelSerializer

from apps.models import Car, CarBrand, CarCategory, CarImage, CarPrice, Feature
from apps.models.cars import CarColor


def _round_rating(value):
    """None until a car has at least one review — never a plausible-looking guess."""
    return round(value, 1) if value is not None else None


class CarPriceModelSerializer(ModelSerializer):
    class Meta:
        model = CarPrice
        exclude = ('id', 'car', 'created_at', 'updated_at',)


class CarFeatureModelSerializer(ModelSerializer):
    class Meta:
        model = Feature
        fields = 'name', 'description', 'icon'


class CarBrandModelSerializer(ModelSerializer):
    class Meta:
        model = CarBrand
        fields = 'id', 'name', 'logo'


class CarCategoryModelSerializer(ModelSerializer):
    class Meta:
        model = CarCategory
        fields = 'id', 'name'


class CarColorModelSerializer(ModelSerializer):
    class Meta:
        model = CarColor
        fields = 'id', 'name'


class CarImageModelSerializer(ModelSerializer):
    class Meta:
        model = CarImage
        fields = 'image',


class CarModelSerializer(ModelSerializer):
    daily_price = SerializerMethodField()
    rating = SerializerMethodField()
    features = CarFeatureModelSerializer(many=True)
    author = HiddenField(default=CurrentUserDefault())
    brand = CharField(source='brand.name', read_only=True)

    class Meta:
        model = Car
        fields = ('id', 'model', 'brand', 'author', 'daily_price', 'rating', 'is_available',
                  'deposit', 'limit_km', 'fuel_type', 'transmission_type', 'features')

    def get_daily_price(self, obj) -> int:
        # `price` is a reverse one-to-one accessor: it raises when unset, but that exception
        # multiply-inherits from AttributeError specifically so getattr's default still works.
        price = getattr(obj, 'price', None)
        return price.daily_price if price else None

    @extend_schema_field(float)
    def get_rating(self, obj):
        # `rating` is the `Avg('reviews__stars')` the viewset annotates the queryset with.
        return _round_rating(getattr(obj, 'rating', None))


class CarDetailModelSerializer(ModelSerializer):
    brand = CharField(source='brand.name')
    # Still named `prices` for the front end, which already unwraps either shape (see
    # lib/pricing.js's priceRow) — but a car has exactly one price row, so this is that one
    # object, not an array of them.
    prices = CarPriceModelSerializer(source='price')
    features = CarFeatureModelSerializer(many=True)
    images = CarImageModelSerializer(many=True)
    similar_cars = SerializerMethodField()
    rating = SerializerMethodField()
    author = HiddenField(default=CurrentUserDefault())

    class Meta:
        model = Car
        fields = ('id', 'model', 'brand', 'prices', 'rating',
                  'features', 'similar_cars',
                  'images', 'author')
        lookup_fields = 'id', 'model'

    @extend_schema_field(CarModelSerializer(many=True))
    def get_similar_cars(self, obj):
        similar = (
            Car.objects.filter(category=obj.category)
            .exclude(id=obj.id)
            .select_related('brand', 'price')
            .prefetch_related('features')
            .annotate(rating=Avg('reviews__stars'))[:4]
        )
        return CarModelSerializer(similar, many=True).data

    @extend_schema_field(float)
    def get_rating(self, obj):
        return _round_rating(getattr(obj, 'rating', None))


class CarWriteSerializer(ModelSerializer):
    """List, edit or pause a car — the P2P host side of `CarModelViewSet`.

    Split from `CarDetailModelSerializer` because a plain `ModelSerializer.create()` cannot
    write a brand *by name* or the nested `prices`/`features`/`images` that serializer reads
    with, and never could: `POST /cars` answered 400 for staff and members alike. `brand`,
    `category` and `color` fall back to ModelSerializer's own FK handling here — a plain id —
    which is what actually round-trips.
    """

    author = HiddenField(default=CurrentUserDefault())
    features = PrimaryKeyRelatedField(many=True, queryset=Feature.objects.all(), required=False)
    images = ListField(child=ImageField(), required=False, write_only=True)

    # CarPrice is a separate table; these are the one row's columns, flattened onto the
    # request body so listing a car is a single call. `daily_price` is the only one a host
    # must supply — see `_price_fields` for how the brackets default from it.
    daily_price = IntegerField(write_only=True)
    one_to_three_day = IntegerField(write_only=True, required=False)
    three_to_seven_day = IntegerField(write_only=True, required=False)
    seven_to_half_month = IntegerField(write_only=True, required=False)
    half_to_one_month = IntegerField(write_only=True, required=False)

    class Meta:
        model = Car
        fields = (
            'id', 'model', 'brand', 'category', 'color', 'year', 'deposit', 'limit_km',
            'fuel_type', 'transmission_type', 'is_available', 'author', 'features', 'images',
            'daily_price', 'one_to_three_day', 'three_to_seven_day', 'seven_to_half_month',
            'half_to_one_month',
        )

    @staticmethod
    def _price_fields(validated_data):
        keys = (
            'daily_price', 'one_to_three_day', 'three_to_seven_day',
            'seven_to_half_month', 'half_to_one_month',
        )
        fields = {key: validated_data.pop(key) for key in keys if key in validated_data}
        # A bracket left unset defaults to the headline rate rather than 0 — apps.pricing
        # treats 0 as "unset" and falls back to daily_price anyway, but storing an actual 0
        # reads as a data-entry mistake to anyone looking at the row, or building a report
        # straight off it.
        daily = fields.get('daily_price')
        if daily is not None:
            for key in keys[1:]:
                fields.setdefault(key, daily)
        return fields

    def create(self, validated_data):
        features = validated_data.pop('features', [])
        images = validated_data.pop('images', [])
        price_fields = self._price_fields(validated_data)

        # DRF's BooleanField special-cases HTML/multipart input: a key missing from the body
        # is read the way a browser reads an unchecked checkbox — False — not "omitted, use
        # the model's default". `self.initial_data` is the raw payload, unaffected by that
        # coercion, so it is what actually answers "did the client send this at all".
        if 'is_available' not in self.initial_data:
            validated_data['is_available'] = True

        car = Car.objects.create(**validated_data)
        CarPrice.objects.create(car=car, **price_fields)
        if features:
            car.features.set(features)
        for image in images:
            CarImage.objects.create(car=car, image=image)
        return car

    def update(self, instance, validated_data):
        features = validated_data.pop('features', None)
        images = validated_data.pop('images', [])
        price_fields = self._price_fields(validated_data)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if price_fields:
            CarPrice.objects.filter(car=instance).update(**price_fields)
        if features is not None:
            instance.features.set(features)
        for image in images:
            CarImage.objects.create(car=instance, image=image)
        return instance
