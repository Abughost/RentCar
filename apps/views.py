import logging

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, connection
from django.db.models import Avg
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view, inline_serializer
from rest_framework import status
from rest_framework.exceptions import APIException, NotAuthenticated, ValidationError
from rest_framework.fields import BooleanField, CharField
from rest_framework.filters import SearchFilter
from rest_framework.generics import (
    CreateAPIView, DestroyAPIView, ListAPIView, ListCreateAPIView, RetrieveAPIView, UpdateAPIView,
)
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.filters import CarPriceFilter
from apps.models import Car, CarBrand, CarCategory, New, Rental, UserProfile
from apps.models.cars import CarColor
from apps.paginations import CustomCursorPagination
from apps.permissions import IsAdminOrReadOnly, IsOwnerOrStaffOrReadOnly, IsRegisteredOrReadOnly, IsRegisteredUser
from apps.serializers import (
    CarBrandModelSerializer, CarCategoryModelSerializer, CarColorModelSerializer, CarDetailModelSerializer,
    CarModelSerializer, CarWriteSerializer, HostRentalSerializer, LoginSerializer, NewsModelSerializer,
    RentModelSerializer, SendCodeSerializer, UserModelSerializer, VerifiedUserModelSerializer, VerifyCodeSerializer,
)
from apps.serializers.auth import build_token_response
from apps.utils import send_code

logger = logging.getLogger(__name__)


class Conflict(APIException):
    """409 — the request was valid, but someone else got there first."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = 'This resource was modified by another request. Please try again.'
    default_code = 'conflict'


@extend_schema_view(list=extend_schema(auth=[]),
                    retrieve=extend_schema(auth=[]))
@extend_schema(tags=['Cars'])
class CarModelViewSet(ModelViewSet):
    """The fleet — and, since P2P listing opened up, every host's own cars too.

    `IsAdminOrReadOnly` used to gate every write, so `POST /cars` was staff-only and the
    front end's "List your car" flow had nowhere real to send a listing. `IsRegisteredOrReadOnly`
    admits any verified member to create; `IsOwnerOrStaffOrReadOnly` then confines edits and
    deletes to the car's own author (staff keep moderating everything, as before).
    """

    # select_related covers the brand column the serializer reads; prefetch_related covers the
    # two reverse relations it walks, which otherwise cost one query per car in the list.
    queryset = (
        Car.objects.select_related('brand', 'price')
        .prefetch_related('features')
        .annotate(rating=Avg('reviews__stars'))
    )
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = CarPriceFilter
    # `brand_name` is not a field — the FK is `brand`, so the path has to be `brand__name`.
    # As written it raised FieldError and answered 500 for every ?search= request.
    search_fields = 'brand__name', 'model'
    permission_classes = [IsRegisteredOrReadOnly, IsOwnerOrStaffOrReadOnly]
    pagination_class = CustomCursorPagination

    def get_queryset(self):
        qs = super().get_queryset()

        # A single lookup (retrieve/update/destroy) is never filtered by availability — a
        # host has to be able to reach their own paused car to un-pause it, and the
        # permission classes above already decide who may read or write it.
        if self.action != 'list':
            return qs

        if self.request.query_params.get('mine') == 'true':
            user = self.request.user
            if not (user and user.is_authenticated):
                raise NotAuthenticated('Sign in to see your own listings.')
            return qs.filter(author=user)

        return qs.filter(is_available=True)

    def get_serializer_class(self):
        if self.action == 'list':
            return CarModelSerializer
        if self.action in ('create', 'update', 'partial_update'):
            return CarWriteSerializer
        return CarDetailModelSerializer


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Car Brand & Categories'])
class CarBrandListCreateAPIView(ListCreateAPIView):
    queryset = CarBrand.objects.all()
    serializer_class = CarBrandModelSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsAdminOrReadOnly]


@extend_schema(tags=['Car Brand & Categories'])
class CarBrandUpdateDestroyAPIView(UpdateAPIView, DestroyAPIView):
    queryset = CarBrand.objects.all()
    serializer_class = CarBrandModelSerializer
    permission_classes = [IsAuthenticated, IsAdminOrReadOnly]
    lookup_field = 'name'


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Car Brand & Categories'])
class CarTypeListCreateAPIView(ListCreateAPIView):
    queryset = CarCategory.objects.all()
    serializer_class = CarCategoryModelSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsAdminOrReadOnly]


@extend_schema(tags=['Car Brand & Categories'])
class CarCategoryRetrieveUpdateDestroyAPIView(UpdateAPIView, DestroyAPIView):
    queryset = CarCategory.objects.all()
    serializer_class = CarCategoryModelSerializer
    permission_classes = [IsAuthenticated, IsAdminOrReadOnly]
    lookup_field = 'name'


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Car Brand & Categories'])
class CarColorListCreateAPIView(ListCreateAPIView):
    """Read-only in practice — no listing flow writes here yet — but open like brand/category
    for the same reason: an admin should be able to add a colour without a migration."""

    queryset = CarColor.objects.all()
    serializer_class = CarColorModelSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsAdminOrReadOnly]


class UserProfileCreateAPIView(CreateAPIView):
    queryset = UserProfile.objects.all()
    serializer_class = VerifiedUserModelSerializer
    permission_classes = [IsAuthenticated]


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
    permission_classes = [IsRegisteredUser]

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


@extend_schema_view(list=extend_schema(auth=[]),
                    retrieve=extend_schema(auth=[]))
@extend_schema(tags=['News'])
class NewsModelViewSet(ModelViewSet):
    queryset = New.objects.all()
    serializer_class = NewsModelSerializer
    permission_classes = [IsAdminOrReadOnly]


@extend_schema(tags=['Auth'], auth=[])
class SendCodeAPIView(APIView):
    """Step 1 of sign-up. Parks username/e-mail/password in Redis behind a one-time code.

    In development the code is printed to the server console rather than e-mailed — see
    OTP_DEBUG_PRINT in settings.
    """

    serializer_class = SendCodeSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payload = {**data['contact'], 'username': data['username'], 'password': data['password']}

        sent, _ttl = send_code(payload)
        if sent:
            return Response({
                'message': f'Verification code sent to {data["email"]}',
                'attempts_left': settings.OTP_MAX_ATTEMPTS,
                'expires_in': settings.OTP_CODE_TIMEOUT,
            })

        # Either the previous code is still inside its resend window or the contact is locked
        # out after too many wrong guesses. Both come back as "wait this long".
        return Response(
            {'message': f'Please wait {_ttl} seconds before requesting another code.',
             'retry_after': _ttl},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )


@extend_schema(tags=['Auth'], auth=[], responses={200: inline_serializer(
    name='VerifyCodeResponse',
    fields={'access': CharField(), 'refresh': CharField(), 'user': UserModelSerializer()},
)})
class VerifyCodeAPIView(APIView):
    """Step 2. A matching code creates the account and signs the customer straight in.

    Tokens come back here so the front end can drop them on the main page without asking for
    the password a second time. A wrong code spends one of OTP_MAX_ATTEMPTS and answers 400
    with how many are left; the last one locks the contact out for OTP_LOCKOUT_TIMEOUT.
    """

    serializer_class = VerifyCodeSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        return Response(
            {'message': 'Account verified', **build_token_response(data['user'])},
            status=status.HTTP_201_CREATED if data['created'] else status.HTTP_200_OK,
        )


@extend_schema(tags=['Auth'], auth=[], responses={200: inline_serializer(
    name='LoginResponse',
    fields={'access': CharField(), 'refresh': CharField(), 'user': UserModelSerializer()},
)})
class LoginAPIView(APIView):
    """Exchange a contact + password for a JWT pair.

    One door for everybody: an OTP-verified customer and the seeded admin use the same endpoint.
    The admin never touches `/auth/send-code`, because `seed_admin` provisions the account
    already verified.
    """

    serializer_class = LoginSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.serializer_class(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        return Response(serializer.get_data(), status=status.HTTP_200_OK)


@extend_schema(tags=['Auth'], auth=[], responses={200: inline_serializer(
    name='AuthStatusResponse',
    fields={'is_authenticated': BooleanField(), 'user': UserModelSerializer(allow_null=True)},
)})
class CheckUserLogin(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        user = request.user
        if user.is_authenticated:
            return Response({'is_authenticated': True, 'user': UserModelSerializer(user).data})
        return Response({'is_authenticated': False, 'user': None})


@extend_schema(tags=['Ops'], auth=[], responses={200: inline_serializer(
    name='HealthResponse',
    fields={'status': CharField(), 'database': CharField(), 'cache': CharField()},
)})
class HealthAPIView(APIView):
    """Readiness probe for the container healthcheck and the load balancer.

    Answers 200 only when the request can actually reach Postgres and Redis — a process that
    is up but cannot serve a query should be taken out of rotation, not left receiving
    traffic. Degradation is reported per dependency so the cause is visible in the probe log.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        report = {'database': self._check(self._ping_database), 'cache': self._check(self._ping_cache)}
        healthy = all(value == 'ok' for value in report.values())

        if not healthy:
            logger.error('Health check failed: %s', report)

        return Response(
            {'status': 'ok' if healthy else 'degraded', **report},
            status=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    @staticmethod
    def _check(probe):
        try:
            probe()
        except Exception as exc:  # noqa: BLE001 — the probe must report, never raise
            return f'error: {exc.__class__.__name__}'
        return 'ok'

    @staticmethod
    def _ping_database():
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')

    @staticmethod
    def _ping_cache():
        cache.set('health:ping', 1, 5)
