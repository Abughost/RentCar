import logging

from django.db import IntegrityError
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.generics import DestroyAPIView, ListAPIView, ListCreateAPIView, RetrieveAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.models import Extra, Rental, UserProfile
from apps.permissions import IsClientAccount, IsRegisteredUser
from apps.pricing import quote_rental
from apps.serializers import HostRentalSerializer, RentalQuoteSerializer, RentModelSerializer

logger = logging.getLogger(__name__)


class Conflict(APIException):
    """409 — the request was valid, but someone else got there first."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = 'This resource was modified by another request. Please try again.'
    default_code = 'conflict'


class OwnRentalsMixin:
    """Scope every rental endpoint to the rows the caller actually booked.

    `Rental.user` points at `UserProfile`, not `User`, so the join has to go one level
    deeper. Filtering in `get_queryset` rather than in a permission class is what makes a
    stranger's booking answer 404 instead of 403: a 403 would confirm the id exists.
    """

    queryset = Rental.objects.select_related('car', 'user__user')

    def get_queryset(self):
        return super().get_queryset().filter(user__user=self.request.user)


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Rentals'])
class RentCarListCreateApiView(OwnRentalsMixin, ListCreateAPIView):
    """The customer's live bookings. Cancelled ones drop out — they belong in the history."""

    serializer_class = RentModelSerializer
    permission_classes = [IsClientAccount, IsRegisteredUser]

    def get_queryset(self):
        return super().get_queryset().exclude(status=Rental.Status.CANCELLED)

    def perform_create(self, serializer):
        try:
            profile = UserProfile.objects.get(user=self.request.user)
        except UserProfile.DoesNotExist:
            # Returning the exception let DRF answer 201 without ever writing a row.
            raise ValidationError({"detail": "UserProfile is missing. Please complete profile first."})

        try:
            rental = serializer.save(user=profile)
        except IntegrityError as exc:
            # The serializer already looked for a clash and found none, so reaching the
            # constraint means a competing booking committed in between. That is a conflict
            # the customer can act on — retry with other dates — not a server fault.
            if 'rental_no_overlapping_booking' not in str(exc):
                raise
            logger.warning('Booking race lost for user %s: %s', self.request.user.pk, exc)
            raise Conflict('This car was just booked for those dates. Please pick another slot.')

        logger.info(
            'Rental %s created for user %s: car=%s %s→%s total=%s',
            rental.id, self.request.user.pk, rental.car_id,
            rental.pick_up_data_time, rental.drop_of_data_time, rental.total_price,
        )


@extend_schema(tags=['Rentals'])
class RentCarRetrieveDestroyAPIView(OwnRentalsMixin, RetrieveAPIView, DestroyAPIView):
    serializer_class = RentModelSerializer
    # No IsAdminOrReadOnly here: cancelling is exactly what a customer must be able to do to
    # their own booking, and the queryset above already keeps them off everyone else's.
    permission_classes = [IsRegisteredUser]

    def perform_destroy(self, instance):
        """Cancel, never delete.

        A booking is a financial record: it may have been paid for, it may need refunding, and
        support has to be able to see that it existed. DELETE stays the verb because that is
        what the client already calls and what "cancel this booking" means to them.
        """
        if instance.status != Rental.Status.CANCELLED:
            instance.status = Rental.Status.CANCELLED
            instance.save(update_fields=['status', 'updated_at'])
            logger.info('Rental %s cancelled by user %s', instance.id, self.request.user.pk)


@extend_schema(tags=['Rentals'])
class RentCarHistoryListAPIView(OwnRentalsMixin, ListAPIView):
    """Everything the customer ever booked, cancellations included."""

    serializer_class = RentModelSerializer
    permission_classes = [IsRegisteredUser]


@extend_schema(tags=['Rentals'])
class HostRentalListAPIView(ListAPIView):
    """The other side of the same table: bookings made *on* a host's own cars.

    This is what the hosting dashboard needs for real earnings, occupancy and "who has it
    right now" — every one of those used to be invented per-car in `lib/owner.js` because
    nothing server-side scoped rentals to the car's author. `IsAuthenticated` rather than
    `IsRegisteredUser`: hosting a car never required the renter's licence-verification step.
    """

    serializer_class = HostRentalSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = Rental.objects.select_related('car', 'user__user').filter(car__author=self.request.user)

        if self.request.query_params.get('active') == 'true':
            now = timezone.now()
            qs = qs.filter(
                pick_up_data_time__lte=now,
                drop_of_data_time__gte=now,
            ).exclude(status=Rental.Status.CANCELLED)

        return qs


@extend_schema(tags=['Rentals'])
class RentalQuoteAPIView(APIView):
    """Price a booking without making one.

    The checkout screen shows a total before the customer commits. Letting the app compute
    that total itself is how the figure on screen and the figure charged drift apart, so it
    asks here and the same `quote_rental` answers both this and the booking that follows.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = RentalQuoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        extras = Extra.objects.filter(code__in=data['extra_codes'], is_active=True)
        quote = quote_rental(
            getattr(data['car'], 'price', None),
            data['pick_up_data_time'],
            data['drop_of_data_time'],
            cover=data['cover'],
            extra_rates=[e.price_per_day for e in extras],
        )

        return Response({
            'days': quote.days,
            'daily_rate': quote.daily_rate,
            'base_total': quote.base_total,
            'cover_total': quote.cover_total,
            'extras_total': quote.extras_total,
            'subtotal': quote.subtotal,
            'tax': quote.tax,
            'total_price': quote.total_price,
        })
