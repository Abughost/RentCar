from django.db.models import CASCADE, DateTimeField, ForeignKey, TextField

from apps.models.base import CreatedBaseModel


class Thread(CreatedBaseModel):
    """One conversation between a car's host and one prospective or actual renter.

    Keyed by car and renter rather than by rental: the car-detail screen offers "Message"
    before anything is booked, so a thread has to be able to exist without a rental behind
    it. The host side is read through `car.author` rather than stored, so a car changing
    hands does not orphan the conversation.
    """

    car = ForeignKey('apps.Car', CASCADE, related_name='threads')
    renter = ForeignKey('apps.User', CASCADE, related_name='threads')

    class Meta:
        unique_together = ('car', 'renter')
        ordering = '-created_at',

    @property
    def host(self):
        return self.car.author

    def __str__(self):
        return f'{self.renter} · {self.car}'


class Message(CreatedBaseModel):
    """One line in a thread. `read_at` is set when the *other* party fetches the thread."""

    thread = ForeignKey('apps.Thread', CASCADE, related_name='messages')
    sender = ForeignKey('apps.User', CASCADE, related_name='sent_messages')
    text = TextField()
    read_at = DateTimeField(null=True, blank=True)

    class Meta:
        ordering = 'created_at',

    def __str__(self):
        return self.text[:40]
