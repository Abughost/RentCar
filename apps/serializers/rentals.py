from django.utils import timezone
from rest_framework.serializers import ModelSerializer, SerializerMethodField, ValidationError

from apps.models import Rental
from apps.pricing import quote_rental


class RentModelSerializer(ModelSerializer):
    """A booking, with the rules the model itself cannot express.

    `user` is excluded because the view binds it to the caller's own `UserProfile`; letting
    the request carry it would let anyone book in someone else's name. `daily_rate`,
    `total_price` and `status` are read-only for the same reason in reverse: they are the
    server's answer, not the client's input.
    """

    class Meta:
        model = Rental
        exclude = 'user',
        read_only_fields = 'status', 'daily_rate', 'total_price'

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
        car = validated_data['car']
        quote = quote_rental(
            getattr(car, 'price', None),
            validated_data['pick_up_data_time'],
            validated_data['drop_of_data_time'],
        )
        validated_data['daily_rate'] = quote.daily_rate
        validated_data['total_price'] = quote.total_price
        return super().create(validated_data)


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
