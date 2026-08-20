from django.db.models import (
    CASCADE, PROTECT, BooleanField, CharField, ForeignKey, PositiveIntegerField, SlugField,
)

from apps.models.base import UUIDBaseModel


class Extra(UUIDBaseModel):
    """A per-day add-on a customer can put on a booking.

    A table rather than an enum because the list and its prices change without a deploy.
    """

    code = SlugField(max_length=40, unique=True)
    name = CharField(max_length=120)
    price_per_day = PositiveIntegerField()
    is_active = BooleanField(default=True)

    class Meta:
        ordering = 'name',

    def __str__(self):
        return self.name


class RentalExtra(UUIDBaseModel):
    """One add-on on one booking, at the price it cost that day.

    `price_per_day` is snapshotted rather than read through the FK, so repricing the
    catalogue never rewrites the history of a completed booking. `Extra` is PROTECTed for the
    same reason: deleting a row would otherwise erase what a customer was charged for.
    """

    rental = ForeignKey('apps.Rental', CASCADE, related_name='extras')
    extra = ForeignKey('apps.Extra', PROTECT, related_name='selections')
    price_per_day = PositiveIntegerField()

    class Meta:
        unique_together = ('rental', 'extra')

    def __str__(self):
        return f'{self.extra} on {self.rental_id}'
