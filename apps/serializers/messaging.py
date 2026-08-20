from rest_framework.fields import SerializerMethodField
from rest_framework.serializers import ModelSerializer

from apps.models import Message, Thread


class MessageModelSerializer(ModelSerializer):
    class Meta:
        model = Message
        fields = 'id', 'text', 'sender', 'read_at', 'created_at'
        # `sender` is bound from request.user in the view. Letting the body carry it would let
        # anyone write a line in somebody else's name — the same rule that keeps `user` off a
        # booking.
        read_only_fields = 'sender', 'read_at', 'created_at'


class ThreadModelSerializer(ModelSerializer):
    car_model = SerializerMethodField()
    counterparty = SerializerMethodField()
    last_message = SerializerMethodField()
    unread_count = SerializerMethodField()

    class Meta:
        model = Thread
        fields = ('id', 'car', 'car_model', 'counterparty',
                  'last_message', 'unread_count', 'created_at')
        read_only_fields = 'created_at',

    def _me(self):
        return getattr(self.context.get('request'), 'user', None)

    def get_car_model(self, obj) -> str:
        return f'{obj.car.brand.name} {obj.car.model}'

    def get_counterparty(self, obj):
        """Whoever the reader is *not* — the app's header shows the other person."""
        me = self._me()
        other = obj.car.author if me and obj.renter_id == me.id else obj.renter
        return {'id': str(other.id), 'name': other.get_username()}

    def get_last_message(self, obj):
        last = obj.messages.last()
        return MessageModelSerializer(last).data if last else None

    def get_unread_count(self, obj) -> int:
        me = self._me()
        if not (me and me.is_authenticated):
            return 0
        return obj.messages.filter(read_at__isnull=True).exclude(sender=me).count()
