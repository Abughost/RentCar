from django.conf import settings
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import (extend_schema, extend_schema_view,
                                   inline_serializer)
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.fields import BooleanField, CharField
from rest_framework.filters import SearchFilter
from rest_framework.generics import (CreateAPIView, DestroyAPIView,
                                     ListAPIView, ListCreateAPIView,
                                     RetrieveAPIView, UpdateAPIView)
from rest_framework.permissions import (AllowAny, IsAuthenticated,
                                        IsAuthenticatedOrReadOnly)
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.filters import CarPriceFilter
from apps.models import Car, CarBrand, CarCategory, New, Rental, UserProfile
from apps.paginations import CustomCursorPagination
from apps.permissions import IsAdminOrReadOnly, IsRegisteredUser
from apps.serializers import (CarBrandModelSerializer,
                              CarCategoryModelSerializer,
                              CarDetailModelSerializer, CarModelSerializer,
                              LoginSerializer, NewsModelSerializer,
                              RentModelSerializer, SendCodeSerializer,
                              UserModelSerializer, VerifiedUserModelSerializer,
                              VerifyCodeSerializer)
from apps.serializers.auth import build_token_response
from apps.utils import send_code


@extend_schema_view(list=extend_schema(auth=[]),
                    retrieve=extend_schema(auth=[]))
@extend_schema(tags=['Cars'])
class CarModelViewSet(ModelViewSet):
    queryset = Car.objects.filter(is_available=True)
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = CarPriceFilter
    search_fields = 'brand_name', 'model'
    permission_classes = [IsAdminOrReadOnly, ]
    pagination_class = CustomCursorPagination

    def get_serializer_class(self):
        if self.action == 'list':
            return CarModelSerializer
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


class UserProfileCreateAPIView(CreateAPIView):
    queryset = UserProfile.objects.all()
    serializer_class = VerifiedUserModelSerializer
    permission_classes = [IsAuthenticated]


@extend_schema_view(get=extend_schema(auth=[]))
@extend_schema(tags=['Rentals'])
class RentCarListCreateApiView(ListCreateAPIView):
    queryset = Rental.objects.all()
    serializer_class = RentModelSerializer
    permission_classes = [IsRegisteredUser]

    def get_queryset(self):
        # Rental.user points at UserProfile, not User, so comparing it against request.user
        # raised ValueError("Must be a UserProfile instance") and 500'd the endpoint.
        return super().get_queryset().filter(user__user=self.request.user)

    def perform_create(self, serializer):
        try:
            profile = UserProfile.objects.get(user=self.request.user)
        except UserProfile.DoesNotExist:
            # Returning the exception let DRF answer 201 without ever writing a row.
            raise ValidationError({"detail": "UserProfile is missing. Please complete profile first."})

        serializer.save(user=profile)


@extend_schema(tags=['Rentals'])
class RentCarRetrieveDestroyAPIView(RetrieveAPIView, DestroyAPIView):
    queryset = Rental.objects.all()
    serializer_class = RentModelSerializer
    permission_classes = [IsRegisteredUser, IsAdminOrReadOnly]


@extend_schema(tags=['Rentals'])
class RentCarHistoryListAPIView(ListAPIView):
    queryset = Rental.objects.all()
    serializer_class = RentModelSerializer
    permission_classes = [IsRegisteredUser, IsAdminOrReadOnly]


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
