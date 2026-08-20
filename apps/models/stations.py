from django.db.models import BooleanField, CharField, DecimalField

from apps.models.base import UUIDBaseModel


class Station(UUIDBaseModel):
    """A named handover point, as the "Pick up near" picker lists them.

    Separate from a car's own coordinates: a car sits wherever its host keeps it, while a
    station is a place both sides already know how to find.
    """

    name = CharField(max_length=120)
    city = CharField(max_length=80, db_index=True)
    latitude = DecimalField(max_digits=9, decimal_places=6)
    longitude = DecimalField(max_digits=9, decimal_places=6)
    is_active = BooleanField(default=True)

    class Meta:
        ordering = 'city', 'name'

    def __str__(self):
        return self.name
