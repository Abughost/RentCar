from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField
from django.db.models import CASCADE, CharField, DateTimeField, ForeignKey, Func, Q, Value
from django.db.models.enums import TextChoices
from django.db.models.fields import PositiveIntegerField

from apps.models.base import CreatedBaseModel


class TsTzRange(Func):
    """`tstzrange(pick_up, drop_of, '[)')` for the exclusion constraint below.

    '[)' — half-open — is what makes touching bookings legal: one customer returning the car
    at 10:00 does not collide with the next one collecting it at 10:00.
    """

    function = 'tstzrange'
    output_field = DateTimeRangeField()


class Rental(CreatedBaseModel):
    class PaymentMethod(TextChoices):
        CASH = 'cash', 'Cash'
        CARD = 'card', 'Card'

    class Cover(TextChoices):
        STANDARD = 'standard', 'Standard'
        ZERO = 'zero', 'Zero excess'
        OWN = 'own', 'Own cover'

    class Status(TextChoices):
        CONFIRMED = 'confirmed', 'Confirmed'
        ACTIVE = 'active', 'Active'
        COMPLETED = 'completed', 'Completed'
        CANCELLED = 'cancelled', 'Cancelled'

    car = ForeignKey('apps.Car', CASCADE, related_name='rentals')
    user = ForeignKey('apps.UserProfile', CASCADE, related_name='rentals')
    pick_up_location = CharField(max_length=255)
    pick_up_data_time = DateTimeField(db_index=True)
    drop_of_location = CharField(max_length=255)
    drop_of_data_time = DateTimeField()
    payment_method = CharField(max_length=4, choices=PaymentMethod.choices, default=PaymentMethod.CARD)

    status = CharField(max_length=10, choices=Status.choices, default=Status.CONFIRMED, db_index=True)

    # What the booking actually costs, computed by apps.pricing when the row is created. The
    # browser runs the same arithmetic to show a total, but these are the figures of record —
    # a client that names its own price is exactly what this exists to stop.
    daily_rate = PositiveIntegerField(default=0)
    # Damage cover and the extras catalogue used to be front-end fictions with nothing behind
    # them; both are modelled now, so the checkout screen's three sections all price for real.
    cover = CharField(max_length=10, choices=Cover.choices, default=Cover.STANDARD)
    cover_total = PositiveIntegerField(default=0)
    extras_total = PositiveIntegerField(default=0)
    tax = PositiveIntegerField(default=0)
    total_price = PositiveIntegerField(default=0)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            # The serializer checks for a clash too, but two requests arriving together can
            # both read "free" before either writes. Only the database can settle that race.
            # Cancelled bookings are excluded, so cancelling really does free the dates.
            ExclusionConstraint(
                name='rental_no_overlapping_booking',
                expressions=[
                    ('car', '='),
                    (TsTzRange('pick_up_data_time', 'drop_of_data_time', Value('[)')), '&&'),
                ],
                condition=~Q(status='cancelled'),
            ),
        ]

    def __str__(self):
        return f'{self.car} · {self.pick_up_data_time:%Y-%m-%d} ({self.status})'
