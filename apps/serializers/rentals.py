from django.utils import timezone
from rest_framework.fields import CharField, ChoiceField, DateTimeField, ListField
from rest_framework.relations import PrimaryKeyRelatedField
from rest_framework.serializers import ModelSerializer, Serializer, SerializerMethodField, ValidationError

from apps.models import Car, Extra, Rental, RentalExtra
from apps.pricing import quote_rental


class RentModelSerializer(ModelSerializer):
    """A booking, with the rules the model itself cannot express.

    `user` is excluded because the view binds it to the caller's own `UserProfile`; letting
    the request carry it would let anyone book in someone else's name. `daily_rate`,
    `total_price` and `status` are read-only for the same reason in reverse: they are the
    server's answer, not the client's input.
    """

    # Codes rather than ids: the app's checkout screen knows its extras by the stable slug
    # the catalogue seeds, and a code survives a re-seed that would change a uuid.
    extra_codes = ListField(child=CharField(), write_only=True, required=False)

    class Meta:
        model = Rental
        exclude = 'user',
        read_only_fields = ('status', 'daily_rate', 'total_price',
                            'cover_total', 'extras_total', 'tax')

    def validate_extra_codes(self, value):
        found = set(Extra.objects.filter(code__in=value, is_active=True).values_list('code', flat=True))
        missing = [code for code in value if code not in found]
        if missing:
            raise ValidationError(f'Unknown extras: {", ".join(missing)}.')
        return value

    def validate(self, attrs):
        # PATCH sends a subset, so fall back to what is already stored before comparing.
        pick_up = attrs.get('pick_up_data_time') or getattr(self.instance, 'pick_up_data_time', None)
        drop_of = attrs.get('drop_of_data_time') or getattr(self.instance, 'drop_of_data_time', None)
        car = attrs.get('car') or getattr(self.instance, 'car', None)

        if pick_up and drop_of and drop_of <= pick_up:
            raise ValidationError({'drop_of_data_time': 'The return must come after the pick-up.'})

        if pick_up and pick_up < timezone.now():
            raise ValidationError({'pick_up_data_time': 'The pick-up cannot be in the past.'})

        if car is not None and not car.is_available:
            raise ValidationError({'car': 'This car is not available to rent.'})

        if car is not None and pick_up and drop_of:
            # Two rentals clash when each starts before the other ends. Touching ends are
            # fine: one customer returns the car at the hour the next one collects it.
            # A database-level ExclusionConstraint backs this up — see Rental.Meta — because
            # two requests arriving together can both read "free" before either writes.
            clashing = Rental.objects.filter(
                car=car,
                pick_up_data_time__lt=drop_of,
                drop_of_data_time__gt=pick_up,
            ).exclude(status=Rental.Status.CANCELLED)

            if self.instance is not None:
                clashing = clashing.exclude(pk=self.instance.pk)

            if clashing.exists():
                raise ValidationError({'car': 'This car is already booked for those dates.'})

        return attrs

    def create(self, validated_data):
        """Price the booking here, so what the browser sent can never become what is charged."""
        codes = validated_data.pop('extra_codes', [])
        extras = list(Extra.objects.filter(code__in=codes, is_active=True))

        car = validated_data['car']
        quote = quote_rental(
            getattr(car, 'price', None),
            validated_data['pick_up_data_time'],
            validated_data['drop_of_data_time'],
            cover=validated_data.get('cover', Rental.Cover.STANDARD),
            extra_rates=[e.price_per_day for e in extras],
        )
        validated_data['daily_rate'] = quote.daily_rate
        validated_data['cover_total'] = quote.cover_total
        validated_data['extras_total'] = quote.extras_total
        validated_data['tax'] = quote.tax
        validated_data['total_price'] = quote.total_price

        rental = super().create(validated_data)
        for extra in extras:
            # The price is copied onto the row so a later repricing cannot rewrite history.
            RentalExtra.objects.create(rental=rental, extra=extra, price_per_day=extra.price_per_day)
        return rental


class HostRentalSerializer(RentModelSerializer):
    """A booking as its host sees it — same fields, plus who booked it.

    `RentModelSerializer` excludes `user` because a customer writing their own booking must
    never name someone else's `UserProfile`. That risk doesn't exist here: this serializer is
    read-only (`HostRentalListAPIView` is a `ListAPIView`), so exposing the renter's name is
    just the dashboard finally answering "who has my car right now" with a real name instead
    of a random pick from `lib/owner.js`'s eight-name list.
    """

    # Declaring it here is enough to add it to the output — `Meta.exclude` only governs
    # model-derived fields, not ones the serializer body declares explicitly.
    renter = SerializerMethodField()

    def get_renter(self, obj):
        return {'first_name': obj.user.first_name, 'last_name': obj.user.last_name}


class RentalQuoteSerializer(Serializer):
    """Input for a dry-run price. Deliberately not a ModelSerializer — nothing is saved."""

    car = PrimaryKeyRelatedField(queryset=Car.objects.all())
    pick_up_data_time = DateTimeField()
    drop_of_data_time = DateTimeField()
    cover = ChoiceField(choices=Rental.Cover.choices, default=Rental.Cover.STANDARD)
    extra_codes = ListField(child=CharField(), required=False, default=list)

    def validate(self, attrs):
        if attrs['drop_of_data_time'] <= attrs['pick_up_data_time']:
            raise ValidationError({'drop_of_data_time': 'The return must come after the pick-up.'})
        return attrs
