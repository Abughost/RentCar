from datetime import timedelta

from django.db.models import Avg
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework.fields import (
    CurrentUserDefault, HiddenField, ImageField, IntegerField, ListField, SerializerMethodField,
)
from rest_framework.relations import PrimaryKeyRelatedField
from rest_framework.serializers import CharField, ModelSerializer

from apps.models import Car, CarBrand, CarCategory, CarImage, CarPrice, Feature, Rental
from apps.models.cars import CarColor
from apps.pricing import recommended_tier_price
from apps.utils import normalize_plate


def _round_rating(value):
    """None until a car has at least one review — never a plausible-looking guess."""
    return round(value, 1) if value is not None else None


PLATE_REVEAL_WINDOW = timedelta(hours=1)


def plate_visible_to(car, user):
    """Who may read a car's number plate.

    The design promises the plate "appears an hour before handover", so it is withheld from
    everyone but the host and a customer whose rental is about to start or already running.
    A cancelled booking reveals nothing — cancelling really does end the relationship.
    """
    if not (user and user.is_authenticated):
        return False
    if car.author_id == user.id:
        return True

    now = timezone.now()
    return Rental.objects.filter(
        car=car,
        user__user=user,
        pick_up_data_time__lte=now + PLATE_REVEAL_WINDOW,
        drop_of_data_time__gte=now,
    ).exclude(status=Rental.Status.CANCELLED).exists()


class PlateFieldMixin:
    """Adds `plate` to the output only for readers entitled to it.

    `to_representation` rather than a SerializerMethodField: a method field would always emit
    the key, and what the design calls for is the field being absent, not null. An absent key
    cannot be mistaken for "this car has no plate".
    """

    def to_representation(self, instance):
        data = super().to_representation(instance)
        user = getattr(self.context.get('request'), 'user', None)
        if plate_visible_to(instance, user):
            data['plate'] = instance.plate
        return data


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


class CarModelSerializer(PlateFieldMixin, ModelSerializer):
    daily_price = SerializerMethodField()
    rating = SerializerMethodField()
    main_image = SerializerMethodField()
    features = CarFeatureModelSerializer(many=True)
    author = HiddenField(default=CurrentUserDefault())
    brand = CharField(source='brand.name', read_only=True)

    class Meta:
        model = Car
        fields = ('id', 'model', 'brand', 'author', 'daily_price', 'rating', 'is_available',
                  'deposit', 'limit_km', 'seats', 'latitude', 'longitude',
                  'fuel_type', 'transmission_type', 'features', 'main_image')

    def get_daily_price(self, obj) -> int:
        # `price` is a reverse one-to-one accessor: it raises when unset, but that exception
        # multiply-inherits from AttributeError specifically so getattr's default still works.
        price = getattr(obj, 'price', None)
        return price.daily_price if price else None

    @extend_schema_field(float)
    def get_rating(self, obj):
        # `rating` is the `Avg('reviews__stars')` the viewset annotates the queryset with.
        return _round_rating(getattr(obj, 'rating', None))

    @extend_schema_field(str)
    def get_main_image(self, obj):
        # `images` is prefetched on the viewset's queryset, so `.all()` here reuses that
        # cache instead of running a query per row — `.first()` would not.
        images = list(obj.images.all())
        if not images:
            return None
        request = self.context.get('request')
        url = images[0].image.url
        return request.build_absolute_uri(url) if request else url

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Set by CarModelViewSet.list only for a proximity search, so a plain listing never
        # implies a distance it did not measure.
        distance = getattr(instance, 'distance_km', None)
        if distance is not None:
            data['distance_km'] = distance
        return data


class CarDetailModelSerializer(PlateFieldMixin, ModelSerializer):
    brand = CharField(source='brand.name')
    # Still named `prices` for the front end, which already unwraps either shape (see
    # lib/pricing.js's priceRow) — but a car has exactly one price row, so this is that one
    # object, not an array of them.
    prices = CarPriceModelSerializer(source='price')
    features = CarFeatureModelSerializer(many=True)
    images = CarImageModelSerializer(many=True)
    similar_cars = SerializerMethodField()
    rating = SerializerMethodField()
    owner = SerializerMethodField()
    author = HiddenField(default=CurrentUserDefault())

    class Meta:
        model = Car
        fields = ('id', 'model', 'brand', 'prices', 'rating',
                  'seats', 'latitude', 'longitude', 'owner',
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

    def get_owner(self, obj):
        """Trust figures for the host, all read off data we already hold.

        Imported inside the method: apps.stats imports models, and pulling it in at module
        scope closes an import cycle through apps.serializers.
        """
        from apps.stats import owner_stats

        return {'name': obj.author.get_username(), **owner_stats(obj.author)}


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
    # Declared explicitly so ModelSerializer does not copy the model field's own RegexValidator
    # (which only accepts the already-canonical "01 A 123 BC" shape) onto this field — that would
    # run before `validate_plate` below gets a chance to normalise looser input like "01a123bc".
    plate = CharField(max_length=20, required=False)

    # CarPrice is a separate table; these are the one row's columns, flattened onto the
    # request body so listing a car is a single call. `daily_price` is the only one a host
    # must supply — see `_price_fields` for how the brackets default from it.
    daily_price = IntegerField(write_only=True)
    one_to_three_day = IntegerField(write_only=True, required=False)
    three_to_seven_day = IntegerField(write_only=True, required=False)
    seven_to_thirty_day = IntegerField(write_only=True, required=False)
    over_thirty_day = IntegerField(write_only=True, required=False)

    class Meta:
        model = Car
        fields = (
            'id', 'model', 'brand', 'category', 'color', 'year', 'deposit', 'limit_km',
            'plate', 'seats', 'latitude', 'longitude',
            'fuel_type', 'transmission_type', 'is_available', 'author', 'features', 'images',
            'daily_price', 'one_to_three_day', 'three_to_seven_day', 'seven_to_thirty_day',
            'over_thirty_day',
        )

    @staticmethod
    def validate_plate(value):
        return normalize_plate(value)

    @staticmethod
    def _price_fields(validated_data):
        keys = (
            'daily_price', 'one_to_three_day', 'three_to_seven_day',
            'seven_to_thirty_day', 'over_thirty_day',
        )
        fields = {key: validated_data.pop(key) for key in keys if key in validated_data}
        # A bracket left unset defaults to its recommended (discounted) price, not the flat
        # headline rate — see apps.pricing.recommended_tier_price. An owner who never opens
        # the length-discount fields still lists a car with real tiered pricing.
        daily = fields.get('daily_price')
        if daily is not None:
            for key in keys[1:]:
                fields.setdefault(key, recommended_tier_price(daily, key))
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
