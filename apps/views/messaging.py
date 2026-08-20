from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListCreateAPIView, get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.serializers import ValidationError
from rest_framework.views import APIView

from apps.models import Car, Thread
from apps.serializers import MessageModelSerializer, ThreadModelSerializer


class ParticipantThreadsMixin:
    """The caller's own threads — as renter, or as the host of the car being discussed.

    Every messaging view starts from this queryset rather than from `Thread.objects.all()`,
    so somebody else's thread is a 404 and not a 403. A 403 would confirm the thread exists,
    which is the leak the 2026-08-16 audit closed on rentals.
    """

    def participant_threads(self):
        user = self.request.user
        return Thread.objects.filter(
            Q(renter=user) | Q(car__author=user),
        ).select_related('car', 'car__brand', 'car__author', 'renter')


@extend_schema(tags=['Messaging'])
class ThreadListCreateAPIView(ParticipantThreadsMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        threads = self.participant_threads()
        serializer = ThreadModelSerializer(threads, many=True, context={'request': request})
        return Response(serializer.data)

    def post(self, request):
        """Get-or-create by car. 201 when it is new, 200 when it already existed.

        Idempotent because the app opens a thread by tapping "Message" on a car, which a
        customer may do repeatedly; each tap must land in the same conversation.
        """
        car_id = request.data.get('car')
        if not car_id:
            raise ValidationError({'car': 'This field is required.'})

        car = get_object_or_404(Car, pk=car_id)
        if car.author_id == request.user.id:
            raise ValidationError({'car': 'You cannot open a conversation about your own car.'})

        thread, created = Thread.objects.get_or_create(car=car, renter=request.user)
        serializer = ThreadModelSerializer(thread, context={'request': request})
        return Response(serializer.data, status=201 if created else 200)


@extend_schema(tags=['Messaging'])
class ThreadMessageListCreateAPIView(ParticipantThreadsMixin, ListCreateAPIView):
    serializer_class = MessageModelSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_thread(self):
        return get_object_or_404(self.participant_threads(), pk=self.kwargs['pk'])

    def get_queryset(self):
        return self.get_thread().messages.select_related('sender')

    def list(self, request, *args, **kwargs):
        thread = self.get_thread()
        # Fetching a thread is what "reading" means here. Only the other side's lines count:
        # marking your own read would zero the counter the moment you opened your own outbox.
        thread.messages.filter(read_at__isnull=True).exclude(sender=request.user).update(
            read_at=timezone.now(),
        )
        serializer = self.get_serializer(thread.messages.select_related('sender'), many=True)
        return Response(serializer.data)

    def perform_create(self, serializer):
        serializer.save(thread=self.get_thread(), sender=self.request.user)
